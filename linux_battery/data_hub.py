import threading
import time
from collections import deque

from gi.repository import GLib, GObject

from linux_battery.core.analytics import assess_health
from linux_battery.core.history import HistoryStore
from linux_battery.core.power_supply import scan_power_supplies
from linux_battery.core.processes import ProcessSampler
from linux_battery.core.recorder import Recorder
from linux_battery.core.system_metrics import SystemMonitor
from linux_battery.core.upower import UPowerClient

LIVE_WINDOW_SECONDS = 30 * 60
BACKGROUND_INTERVAL_SECONDS = 15
SIGNAL_DEBOUNCE_MS = 250
STATISTICS_REFRESH_SECONDS = 120
LIVE_KEYS = ("percent", "power", "voltage", "current", "temperature", "cpu_power")


class DataHub(GObject.Object):
    __gsignals__ = {
        "updated": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "processes-updated": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "profile-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, settings, notify):
        super().__init__()
        self.settings = settings
        self.store = HistoryStore()
        self.upower = UPowerClient()
        self.system = SystemMonitor()
        self.process_sampler = ProcessSampler()
        self.recorder = Recorder(self.store, settings, notify)
        self.snapshot = None
        self.metrics = None
        self.assessment = None
        self.statistics_day = None
        self.statistics_week = None
        self.statistics_time = 0
        self.processes = []
        self.process_consumers = 0
        self.power_profile = None
        self.power_profiles = []
        self.battery_object_path = None
        self.live = {key: deque(maxlen=2000) for key in LIVE_KEYS}
        self.background = False
        self.poll_source = None
        self.debounce_source = None
        self.busy = False
        self.lock = threading.Lock()

    def start(self):
        threading.Thread(target=self.bootstrap, daemon=True).start()

    def bootstrap(self):
        snapshot = scan_power_supplies()
        battery_name = snapshot.batteries[0].name if snapshot.batteries else None
        self.battery_object_path = self.upower.battery_path(battery_name)
        if self.recorder.lock.acquire() and self.store.is_empty():
            self.store.import_upower_history(self.upower, self.battery_object_path, snapshot.battery)
        for row in self.store.recent_rows(LIVE_WINDOW_SECONDS):
            timestamp = row[0]
            for key, value in zip(("percent", "power", "voltage", "current", "temperature"), row[1:]):
                if value is not None:
                    self.live[key].append((timestamp, value))
        self.power_profile, self.power_profiles = self.upower.power_profiles()
        self.refresh_statistics()
        GLib.idle_add(self.on_bootstrapped)

    def on_bootstrapped(self):
        self.upower.subscribe(self.on_upower_signal)
        self.poll()
        self.schedule()
        return GLib.SOURCE_REMOVE

    @property
    def interval(self):
        return BACKGROUND_INTERVAL_SECONDS if self.background else max(1, int(self.settings.get("refresh_interval")))

    def schedule(self):
        if self.poll_source:
            GLib.source_remove(self.poll_source)
        self.poll_source = GLib.timeout_add_seconds(self.interval, self.on_poll_timer)

    def on_poll_timer(self):
        self.poll()
        return GLib.SOURCE_CONTINUE

    def set_background(self, background):
        if self.background != background:
            self.background = background
            self.schedule()
            if not background:
                self.poll()

    def on_upower_signal(self, path):
        if path == "/org/freedesktop/UPower/PowerProfiles" or "PowerProfiles" in path:
            self.refresh_profiles_async()
            return
        if self.debounce_source:
            return
        self.debounce_source = GLib.timeout_add(SIGNAL_DEBOUNCE_MS, self.on_debounced_signal)

    def on_debounced_signal(self):
        self.debounce_source = None
        self.poll(force_sample=True)
        return GLib.SOURCE_REMOVE

    def poll(self, force_sample=False):
        if self.busy:
            return
        self.busy = True
        want_processes = self.process_consumers > 0 and not self.background
        threading.Thread(target=self.collect, args=(force_sample, want_processes), daemon=True).start()

    def collect(self, force_sample, want_processes):
        try:
            snapshot = scan_power_supplies()
            metrics = self.system.sample()
            processes = self.process_sampler.sample(10) if want_processes else None
            with self.lock:
                self.recorder.process(snapshot, force_sample)
            if time.time() - self.statistics_time > STATISTICS_REFRESH_SECONDS:
                self.refresh_statistics()
            assessment = assess_health(snapshot.battery, self.statistics_week, self.power_profile, not snapshot.ac_online)
        except Exception:
            self.busy = False
            raise
        GLib.idle_add(self.publish, snapshot, metrics, processes, assessment)

    def refresh_statistics(self):
        now = time.time()
        midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
        self.statistics_day = self.store.statistics(midnight)
        self.statistics_week = self.store.statistics(now - 7 * 86400)
        self.statistics_time = now

    def publish(self, snapshot, metrics, processes, assessment):
        self.busy = False
        self.snapshot = snapshot
        self.metrics = metrics
        self.assessment = assessment
        battery = snapshot.battery
        timestamp = snapshot.timestamp
        if battery:
            for key, value in (("percent", battery.percent), ("power", battery.power), ("voltage", battery.voltage),
                               ("current", battery.current), ("temperature", battery.temperature)):
                if value is not None:
                    self.live[key].append((timestamp, value))
        if metrics.cpu_package_power is not None:
            self.live["cpu_power"].append((timestamp, metrics.cpu_package_power))
        cutoff = timestamp - LIVE_WINDOW_SECONDS
        for series in self.live.values():
            while series and series[0][0] < cutoff:
                series.popleft()
        self.emit("updated")
        if processes is not None:
            self.processes = processes
            self.emit("processes-updated")
        return GLib.SOURCE_REMOVE

    def live_points(self, key):
        return list(self.live[key])

    def acquire_processes(self):
        self.process_consumers += 1

    def release_processes(self):
        self.process_consumers = max(0, self.process_consumers - 1)

    def refresh_profiles_async(self):
        def worker():
            active, profiles = self.upower.power_profiles()
            GLib.idle_add(self.apply_profiles, active, profiles)

        threading.Thread(target=worker, daemon=True).start()

    def apply_profiles(self, active, profiles):
        if (active, profiles) != (self.power_profile, self.power_profiles):
            self.power_profile, self.power_profiles = active, profiles
            self.emit("profile-changed")
        return GLib.SOURCE_REMOVE

    def set_power_profile(self, profile, callback):
        def finished(success, message):
            if success:
                self.power_profile = profile
                self.emit("profile-changed")
            callback(success, message)

        self.upower.set_power_profile(profile, finished)

    def shutdown(self):
        if self.poll_source:
            GLib.source_remove(self.poll_source)
            self.poll_source = None
        self.recorder.release()
