import time
from collections import deque

from linux_battery.core.history import RecorderLock

PRUNE_INTERVAL_SECONDS = 6 * 3600
DRAIN_WINDOW_SECONDS = 180
DRAIN_FACTOR = 1.7
DRAIN_MINIMUM_WATTS = 8
DRAIN_COOLDOWN_SECONDS = 1800


class AlertEngine:
    def __init__(self, settings, notify):
        self.settings = settings
        self.notify = notify
        self.fired_levels = set()
        self.limit_notified = False
        self.hot_notified = False
        self.drain_samples = deque()
        self.last_drain_alert = 0
        self.baseline_drain = None

    def set_baseline(self, watts):
        self.baseline_drain = watts

    def evaluate(self, snapshot, previous):
        if not self.settings.get("notifications"):
            return
        battery = snapshot.battery
        if not battery:
            return
        self.check_charger(snapshot, previous)
        self.check_levels(battery)
        self.check_limit(battery, snapshot.ac_online)
        self.check_temperature(battery)
        self.check_drain(battery, snapshot.timestamp)

    def check_charger(self, snapshot, previous):
        if not self.settings.get("notify_charger") or previous is None or previous.ac_online == snapshot.ac_online:
            return
        battery = snapshot.battery
        percent = f"{battery.percent:.0f}%" if battery and battery.percent is not None else ""
        if snapshot.ac_online:
            self.notify("charger", "Charger connected", f"Battery at {percent}", "normal")
        else:
            self.notify("charger", "Running on battery", f"Battery at {percent}", "normal")

    def check_levels(self, battery):
        if battery.percent is None:
            return
        if not battery.is_discharging:
            self.fired_levels.clear()
            return
        levels = sorted({self.settings.get("low_level"), self.settings.get("critical_level"), 5}, reverse=True)
        for level in levels:
            if battery.percent <= level and level not in self.fired_levels:
                self.fired_levels.update(value for value in levels if value >= level)
                critical = level <= self.settings.get("critical_level")
                remaining = battery.hours_to_empty
                detail = f"{battery.percent:.0f}% remaining"
                if remaining:
                    detail += f", about {int(remaining * 60)} minutes left"
                self.notify("level", "Battery critically low" if critical else "Battery low", detail + ". Connect a charger.", "urgent" if critical else "high")
                break

    def check_limit(self, battery, ac_online):
        if not self.settings.get("notify_charge_limit"):
            return
        reached = ac_online and battery.status in ("Full", "Not charging") and battery.percent is not None and battery.percent >= (battery.charge_end_threshold or 100) - 1
        if reached and not self.limit_notified:
            self.limit_notified = True
            limit = battery.charge_end_threshold
            title = f"Charged to {limit}%" if limit and limit < 100 else "Battery fully charged"
            self.notify("limit", title, "Charging has stopped to protect the battery.", "low")
        elif battery.is_discharging or (battery.percent is not None and battery.percent < (battery.charge_start_threshold or 95) - 2):
            self.limit_notified = False

    def check_temperature(self, battery):
        if battery.temperature is None:
            return
        threshold = self.settings.get("high_temperature")
        if battery.temperature >= threshold and not self.hot_notified:
            self.hot_notified = True
            self.notify("temperature", "Battery is hot", f"{battery.temperature:.1f} °C. Let the device cool down.", "high")
        elif battery.temperature < threshold - 3:
            self.hot_notified = False

    def check_drain(self, battery, timestamp):
        if not self.settings.get("notify_drain") or not battery.is_discharging or not battery.power:
            self.drain_samples.clear()
            return
        self.drain_samples.append((timestamp, battery.power))
        while self.drain_samples and timestamp - self.drain_samples[0][0] > DRAIN_WINDOW_SECONDS:
            self.drain_samples.popleft()
        if not self.baseline_drain or timestamp - self.last_drain_alert < DRAIN_COOLDOWN_SECONDS:
            return
        span = self.drain_samples[-1][0] - self.drain_samples[0][0]
        if span < DRAIN_WINDOW_SECONDS * 0.8:
            return
        average = sum(power for _, power in self.drain_samples) / len(self.drain_samples)
        if average >= DRAIN_MINIMUM_WATTS and average >= self.baseline_drain * DRAIN_FACTOR:
            self.last_drain_alert = timestamp
            self.notify("drain", "Unusual battery drain",
                        f"Using {average:.1f} W, versus your usual {self.baseline_drain:.1f} W. Check the Power tab for busy apps.", "normal")


class Recorder:
    def __init__(self, store, settings, notify):
        self.store = store
        self.settings = settings
        self.lock = RecorderLock()
        self.alerts = AlertEngine(settings, notify)
        self.previous = None
        self.last_sample_time = 0
        self.last_prune_time = 0
        self.capacity_recorded_day = None

    @property
    def active(self):
        return self.lock.held

    def refresh_baseline(self):
        statistics = self.store.statistics(time.time() - 7 * 86400)
        self.alerts.set_baseline(statistics.average_discharge_rate)

    def process(self, snapshot, force_sample=False):
        if not self.lock.acquire():
            self.previous = snapshot
            return False
        battery = snapshot.battery
        previous = self.previous
        if previous is not None:
            if previous.ac_online != snapshot.ac_online:
                adapters = ", ".join(adapter.display_name for adapter in snapshot.active_adapters) or None
                self.store.add_event("plugged" if snapshot.ac_online else "unplugged", adapters, snapshot.timestamp)
                force_sample = True
            previous_battery = previous.battery
            if battery and previous_battery and previous_battery.status != battery.status:
                self.store.add_event("status", battery.status, snapshot.timestamp)
                force_sample = True
        if force_sample or snapshot.timestamp - self.last_sample_time >= self.settings.get("sample_interval"):
            self.store.add_sample(snapshot)
            self.last_sample_time = snapshot.timestamp
        today = time.strftime("%Y-%m-%d")
        if battery and self.capacity_recorded_day != today:
            self.store.record_capacity(battery)
            self.capacity_recorded_day = today
            self.refresh_baseline()
        if snapshot.timestamp - self.last_prune_time > PRUNE_INTERVAL_SECONDS:
            self.store.prune(self.settings.get("retention_days"))
            self.last_prune_time = snapshot.timestamp
        self.alerts.evaluate(snapshot, previous)
        self.previous = snapshot
        return True

    def release(self):
        self.lock.release()
