from gi.repository import Gio, GLib

from linux_battery import MONITOR_ID
from linux_battery.core.notifications import send_notification
from linux_battery.core.history import HistoryStore
from linux_battery.core.power_supply import scan_power_supplies
from linux_battery.core.recorder import Recorder
from linux_battery.core.settings import Settings
from linux_battery.core.upower import UPowerClient

TICK_SECONDS = 20
SIGNAL_DEBOUNCE_MS = 500


class MonitorService(Gio.Application):
    def __init__(self):
        super().__init__(application_id=MONITOR_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.recorder = None
        self.debounce_source = None

    def do_startup(self):
        Gio.Application.do_startup(self)
        self.hold()
        self.settings = Settings()
        self.store = HistoryStore()
        self.upower = UPowerClient()
        self.recorder = Recorder(self.store, self.settings, self.notify)
        snapshot = scan_power_supplies()
        if self.recorder.lock.acquire() and self.store.is_empty() and snapshot.batteries:
            path = self.upower.battery_path(snapshot.batteries[0].name)
            self.store.import_upower_history(self.upower, path, snapshot.battery)
        self.upower.subscribe(self.on_upower_signal)
        self.tick(force=True)
        GLib.timeout_add_seconds(TICK_SECONDS, self.on_timer)

    def do_activate(self):
        pass

    def do_shutdown(self):
        if self.recorder:
            self.recorder.release()
        Gio.Application.do_shutdown(self)

    def notify(self, identifier, title, body, priority):
        send_notification(self, identifier, title, body, priority)

    def on_timer(self):
        self.tick()
        return GLib.SOURCE_CONTINUE

    def on_upower_signal(self, path):
        if self.debounce_source or "PowerProfiles" in path:
            return
        self.debounce_source = GLib.timeout_add(SIGNAL_DEBOUNCE_MS, self.on_debounced)

    def on_debounced(self):
        self.debounce_source = None
        self.tick(force=True)
        return GLib.SOURCE_REMOVE

    def tick(self, force=False):
        self.settings.reload_if_changed()
        self.recorder.process(scan_power_supplies(), force)
