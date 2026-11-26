import os
import threading
import time

from gi.repository import Adw, GLib, Gtk

from linux_battery.core import formatting
from linux_battery.core.analytics import charging_speed
from linux_battery.pages.base import Page
from linux_battery.widgets.components import InfoRow, box, pill, set_pill

EVENT_REFRESH_SECONDS = 20
EVENT_TITLES = {"plugged": "Charger connected", "unplugged": "Charger disconnected"}


class AdapterGroup(Adw.PreferencesGroup):
    __gtype_name__ = "LinuxBatteryAdapterGroup"

    def __init__(self, adapter):
        super().__init__(title=adapter.display_name)
        self.state = pill("", "neutral")
        self.set_header_suffix(self.state)
        self.rows = {}
        for key, title, subtitle in (
            ("kind", "Supply type", None),
            ("usb_types", "Supported protocols", "USB Power Delivery modes advertised by the port"),
            ("usb_type", "Negotiated protocol", None),
            ("voltage", "Voltage", None),
            ("current", "Current", None),
            ("voltage_range", "Voltage range", None),
            ("current_max", "Maximum current", None),
            ("max_power", "Maximum power", "Voltage × current limit"),
            ("input_power", "Input power", None),
            ("driver", "Driver", None),
        ):
            self.rows[key] = InfoRow(title, subtitle)
            self.add(self.rows[key])
        try:
            self.driver = os.path.basename(os.readlink(f"{adapter.path}/device/driver"))
        except OSError:
            self.driver = None

    def update(self, adapter):
        set_pill(self.state, "Connected" if adapter.online else "Disconnected", "success" if adapter.online else "neutral")
        rows = self.rows
        rows["kind"].set_value({"Mains": "Mains (AC)", "USB": "USB"}.get(adapter.kind, adapter.kind))
        rows["usb_types"].set_value(", ".join(adapter.usb_types) if adapter.usb_types else None)
        rows["usb_types"].set_visible(bool(adapter.usb_types))
        rows["usb_type"].set_value(adapter.usb_type if adapter.online else "No device attached")
        rows["usb_type"].set_visible(bool(adapter.usb_types))
        has_electrical = any(value is not None for value in (adapter.voltage, adapter.current, adapter.voltage_max, adapter.current_max))
        for key in ("voltage", "current", "voltage_range", "current_max", "max_power", "input_power"):
            rows[key].set_visible(has_electrical)
        rows["voltage"].set_value(formatting.number(adapter.voltage, 2, "V") if adapter.online else formatting.DASH)
        rows["current"].set_value(formatting.number(adapter.current, 2, "A") if adapter.online else formatting.DASH)
        if adapter.voltage_min is not None or adapter.voltage_max is not None:
            rows["voltage_range"].set_value(f"{formatting.number(adapter.voltage_min, 1)} – {formatting.number(adapter.voltage_max, 1, 'V')}")
        rows["current_max"].set_value(formatting.number(adapter.current_max, 2, "A") if adapter.current_max else None)
        rows["max_power"].set_value(formatting.number(adapter.max_power, 1, "W") if adapter.max_power else None)
        rows["input_power"].set_value(formatting.number(adapter.input_power, 1, "W") if adapter.input_power else None)
        rows["driver"].set_value(self.driver)


class ChargerPage(Page):
    __gtype_name__ = "LinuxBatteryChargerPage"

    def __init__(self, hub, toast):
        super().__init__(hub, toast)
        self.preferences = Adw.PreferencesPage()
        self.preferences.set_vexpand(True)
        self.append(self.preferences)

        status = Adw.PreferencesGroup(title="Charging Status")
        self.status_pill = pill("", "neutral")
        status.set_header_suffix(self.status_pill)
        self.rows = {}
        for key, title, subtitle in (
            ("source", "Power source", None),
            ("state", "Battery state", None),
            ("power", "Charging power", "Energy flowing into the battery"),
            ("speed", "Charging speed", "Trickle under 7.5 W · Standard to 30 W · Fast to 65 W · Rapid above"),
            ("time", "Time to full", None),
            ("limit", "Charge limit", None),
            ("connected_since", "Connected since", None),
        ):
            self.rows[key] = InfoRow(title, subtitle)
            status.add(self.rows[key])
        self.preferences.add(status)

        self.adapters_group_anchor = status
        self.adapter_groups = {}

        statistics = Adw.PreferencesGroup(title="Charging Statistics", description="Last 7 days")
        for key, title in (("ac_time", "Time on AC power"), ("charged", "Energy charged"),
                           ("charge_rate", "Average charging rate"), ("sessions", "Charging sessions")):
            self.rows[key] = InfoRow(title)
            statistics.add(self.rows[key])
        self.statistics_group = statistics

        self.events_group = Adw.PreferencesGroup(title="Connection History")
        self.event_rows = []
        self.empty_events = Adw.ActionRow(title="No connection events recorded yet")
        self.empty_events.add_css_class("dim-label")
        self.events_group.add(self.empty_events)
        self.events_loaded_at = 0
        self.last_ac_state = None
        self.plugged_since = None

        self.entrance_targets = [self.preferences]
        self.groups_ordered = False

    def ensure_groups(self, adapters):
        changed = False
        for adapter in adapters:
            if adapter.name not in self.adapter_groups:
                self.adapter_groups[adapter.name] = AdapterGroup(adapter)
                changed = True
        if changed or not self.groups_ordered:
            for group in list(self.adapter_groups.values()) + [self.statistics_group, self.events_group]:
                if group.get_parent():
                    self.preferences.remove(group)
            ordered = sorted(adapters, key=lambda adapter: (not adapter.online, adapter.kind != "Mains", adapter.name))
            for adapter in ordered:
                self.preferences.add(self.adapter_groups[adapter.name])
            self.preferences.add(self.statistics_group)
            self.preferences.add(self.events_group)
            self.groups_ordered = True
            self.preferences.scroll_to_top()

    def refresh(self):
        snapshot = self.hub.snapshot
        battery = snapshot.battery
        self.ensure_groups(snapshot.adapters)
        for adapter in snapshot.adapters:
            self.adapter_groups[adapter.name].update(adapter)

        active = snapshot.active_adapters
        set_pill(self.status_pill, "Plugged in" if snapshot.ac_online else "On battery", "success" if snapshot.ac_online else "warning")
        self.rows["source"].set_value(", ".join(adapter.display_name for adapter in active) or "Battery")
        if battery:
            self.rows["state"].set_value(battery.status)
            charging = battery.is_charging
            self.rows["power"].set_value(formatting.number(battery.power, 2, "W") if charging else "Not charging")
            self.rows["speed"].set_value(charging_speed(battery.power) if charging else formatting.DASH)
            self.rows["time"].set_value(formatting.duration_hours(battery.hours_to_full) if battery.hours_to_full else formatting.DASH)
            if battery.thresholds_supported:
                self.rows["limit"].set_value(f"Starts below {battery.charge_start_threshold}%, stops at {battery.charge_end_threshold}%")
            else:
                self.rows["limit"].set_value("Not supported")
        statistics = self.hub.statistics_week
        if statistics:
            self.rows["ac_time"].set_value(formatting.duration_seconds(statistics.ac_seconds))
            self.rows["charged"].set_value(formatting.number(statistics.energy_charged, 1, "Wh"))
            self.rows["charge_rate"].set_value(formatting.number(statistics.average_charge_rate, 1, "W"))
        if self.last_ac_state != snapshot.ac_online or time.time() - self.events_loaded_at > EVENT_REFRESH_SECONDS:
            self.last_ac_state = snapshot.ac_online
            self.events_loaded_at = time.time()
            threading.Thread(target=self.load_events, daemon=True).start()
        self.rows["connected_since"].set_value(formatting.relative_time(self.plugged_since) if snapshot.ac_online and self.plugged_since else formatting.DASH)

    def load_events(self):
        events = self.hub.store.events(time.time() - 30 * 86400, ("plugged", "unplugged"), 40)
        GLib.idle_add(self.apply_events, events)

    def apply_events(self, events):
        for row in self.event_rows:
            self.events_group.remove(row)
        self.event_rows = []
        self.empty_events.set_visible(not events)
        week_start = time.time() - 7 * 86400
        sessions = sum(1 for timestamp, kind, _ in events if kind == "plugged" and timestamp >= week_start)
        self.rows["sessions"].set_value(str(sessions))
        latest_plug = next((timestamp for timestamp, kind, _ in events if kind == "plugged"), None)
        self.plugged_since = latest_plug
        for index, (timestamp, kind, detail) in enumerate(events[:12]):
            newer = events[index - 1][0] if index > 0 else None
            row = Adw.ActionRow(title=EVENT_TITLES.get(kind, kind), subtitle=formatting.full_timestamp(timestamp))
            dot = Gtk.Box(valign=Gtk.Align.CENTER)
            dot.add_css_class("event-dot")
            dot.add_css_class(f"event-{kind}")
            row.add_prefix(dot)
            suffix = box(spacing=2)
            suffix.set_valign(Gtk.Align.CENTER)
            if detail:
                hint = Gtk.Label(label=detail, xalign=1.0)
                hint.add_css_class("dim-label")
                suffix.append(hint)
            if newer:
                lasted = Gtk.Label(label=f"lasted {formatting.duration_seconds(newer - timestamp)}", xalign=1.0)
                lasted.add_css_class("caption")
                lasted.add_css_class("dim-label")
                suffix.append(lasted)
            row.add_suffix(suffix)
            self.events_group.add(row)
            self.event_rows.append(row)
        if self.hub.snapshot:
            self.rows["connected_since"].set_value(formatting.relative_time(latest_plug) if self.hub.snapshot.ac_online and latest_plug else formatting.DASH)
        return GLib.SOURCE_REMOVE
