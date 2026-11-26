from gi.repository import Gtk

from linux_battery.core import formatting
from linux_battery.data_hub import LIVE_WINDOW_SECONDS
from linux_battery.pages.base import Page
from linux_battery.widgets.share_bar import ShareBar
from linux_battery.widgets.components import (
    ChartCard, Segmented, StatTile, box, flow_append, flow_grid, label, scrolled_page,
)

PROFILES = (
    ("power-saver", "Power Saver", "power-profile-power-saver-symbolic"),
    ("balanced", "Balanced", "power-profile-balanced-symbolic"),
    ("performance", "Performance", "power-profile-performance-symbolic"),
)
PROFILE_DESCRIPTIONS = {
    "power-saver": "Lower performance and quieter fans, for the longest battery life.",
    "balanced": "Standard performance with efficient power use.",
    "performance": "Maximum performance, with higher power draw and more heat.",
}


class ProcessRow(Gtk.ListBoxRow):
    __gtype_name__ = "LinuxBatteryProcessRow"

    def __init__(self):
        super().__init__(activatable=False, selectable=False)
        content = box(Gtk.Orientation.HORIZONTAL, 12, margin=10)
        names = box(spacing=2)
        names.set_size_request(180, -1)
        self.name = label("", ["process-name"], ellipsize=True)
        self.detail = label("", ["section-caption"], ellipsize=True)
        names.append(self.name)
        names.append(self.detail)
        content.append(names)
        self.bar = Gtk.ProgressBar(valign=Gtk.Align.CENTER, hexpand=True)
        self.bar.add_css_class("process-bar")
        content.append(self.bar)
        self.value = label("", ["numeric", "row-value"], xalign=1.0)
        self.value.set_size_request(120, -1)
        content.append(self.value)
        self.set_child(content)

    def update(self, usage, estimated_watts):
        self.name.set_text(usage.name)
        instances = f"{usage.count} processes" if usage.count > 1 else "1 process"
        self.detail.set_text(f"{instances} · {usage.cpu_percent:.1f}% of one core")
        self.bar.set_fraction(min(1.0, usage.share))
        watts = f" · ≈{estimated_watts:.1f} W" if estimated_watts else ""
        self.value.set_text(f"{usage.share * 100:.0f}%{watts}")


class PowerPage(Page):
    __gtype_name__ = "LinuxBatteryPowerPage"

    def __init__(self, hub, toast):
        super().__init__(hub, toast)
        content = box(spacing=18, css=["page-content"])
        self.append(scrolled_page(content))

        profile_card = box(Gtk.Orientation.HORIZONTAL, 18, css=["card", "score-card"])
        profile_text = box(spacing=4)
        profile_text.set_hexpand(True)
        profile_text.append(label("Power profile", ["section-title"]))
        self.profile_description = label("", ["section-caption"], wrap=True)
        profile_text.append(self.profile_description)
        profile_card.append(profile_text)
        self.profiles = Segmented(PROFILES, hub.power_profile or "balanced", self.on_profile_selected)
        self.profiles.set_valign(Gtk.Align.CENTER)
        profile_card.append(self.profiles)
        self.profile_card = profile_card
        content.append(profile_card)

        tiles = flow_grid(2, 3)
        self.tiles = {
            "battery": StatTile("Battery power", "battery-level-80-symbolic", "W", 2, "accent"),
            "cpu": StatTile("CPU package power", "power-profile-performance-symbolic", "W", 2, "accent"),
            "cpu_temperature": StatTile("CPU temperature", "weather-clear-symbolic", "°C", 0),
            "frequency": StatTile("CPU frequency", "view-refresh-symbolic", "GHz", 2),
            "load": StatTile("Load average", "view-grid-symbolic", "", 2),
            "brightness": StatTile("Screen brightness", "weather-clear-symbolic", "%", 0),
        }
        for tile in self.tiles.values():
            flow_append(tiles, tile)
        content.append(tiles)

        content.append(label("Live electrical readings", ["section-title"]))
        charts = flow_grid(1, 2)
        self.power_chart = ChartCard("Battery power", "W", "orange", 2, floor=0, live_window=LIVE_WINDOW_SECONDS, min_span=2)
        self.voltage_chart = ChartCard("Voltage", "V", "purple", 3, live_window=LIVE_WINDOW_SECONDS, min_span=0.2)
        self.current_chart = ChartCard("Current", "A", "teal", 3, floor=0, live_window=LIVE_WINDOW_SECONDS, min_span=0.5)
        self.cpu_chart = ChartCard("CPU package power", "W", "red", 2, floor=0, live_window=LIVE_WINDOW_SECONDS, min_span=2,
                                   empty_text="Needs root access to RAPL counters")
        for chart in (self.power_chart, self.voltage_chart, self.current_chart, self.cpu_chart):
            flow_append(charts, chart)
        content.append(charts)

        statistics = box(spacing=12, css=["card", "score-card"])
        statistics.append(label("Usage statistics", ["section-title"]))
        stat_grid = flow_grid(2, 4)
        self.statistic_tiles = {
            "today_energy": StatTile("Energy used today", "battery-level-80-symbolic", "Wh", 1),
            "week_energy": StatTile("Energy used, 7 days", "battery-level-80-symbolic", "Wh", 1),
            "discharge_rate": StatTile("Average drain", "power-profile-balanced-symbolic", "W", 1),
            "charge_rate": StatTile("Average charge rate", "ac-adapter-symbolic", "W", 1),
        }
        for tile in self.statistic_tiles.values():
            flow_append(stat_grid, tile)
        statistics.append(stat_grid)
        share_header = box(Gtk.Orientation.HORIZONTAL, 8)
        self.battery_share_label = label("On battery —", ["row-value"])
        self.ac_share_label = label("On AC —", ["row-value"], xalign=1.0)
        self.ac_share_label.set_hexpand(True)
        share_header.append(self.battery_share_label)
        share_header.append(self.ac_share_label)
        statistics.append(share_header)
        self.share_bar = ShareBar("orange", "blue")
        statistics.append(self.share_bar)
        statistics.append(label("Share of time on battery vs. AC over the last 7 days", ["section-caption"]))
        content.append(statistics)

        processes = box(spacing=10)
        header = box(Gtk.Orientation.HORIZONTAL, 8)
        header.append(label("Top energy consumers", ["section-title"]))
        self.process_hint = label("", ["section-caption"], xalign=1.0, wrap=True)
        self.process_hint.set_hexpand(True)
        header.append(self.process_hint)
        processes.append(header)
        self.process_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.process_list.add_css_class("boxed-list")
        self.process_rows = []
        processes.append(self.process_list)
        content.append(processes)

        self.entrance_targets = [profile_card, tiles, charts, statistics, processes]
        hub.connect("processes-updated", self.on_processes)
        hub.connect("profile-changed", self.on_profile_changed)
        self.connect("map", lambda *_: hub.acquire_processes())
        self.connect("unmap", lambda *_: hub.release_processes())
        self.on_profile_changed(hub)

    def narrow_setters(self):
        return [(self.profile_card, "orientation", Gtk.Orientation.VERTICAL)]

    def on_profile_changed(self, hub):
        profile = hub.power_profile
        self.profile_card.set_visible(bool(hub.power_profiles))
        if profile:
            self.profiles.set_active(profile)
            self.profile_description.set_text(PROFILE_DESCRIPTIONS.get(profile, profile))

    def on_profile_selected(self, profile):
        if profile == self.hub.power_profile:
            return

        def finished(success, message):
            if not success:
                self.toast(f"Couldn't switch profile: {message}")
                self.on_profile_changed(self.hub)
            else:
                self.toast(f"Switched to {dict((name, title) for name, title, _ in PROFILES).get(profile, profile)}")

        self.hub.set_power_profile(profile, finished)

    def refresh(self):
        snapshot = self.hub.snapshot
        battery = snapshot.battery
        metrics = self.hub.metrics
        if battery:
            direction = "Charging" if battery.is_charging else "Discharging" if battery.is_discharging else "Idle"
            self.tiles["battery"].set_value(battery.power, direction)
        if metrics:
            if metrics.cpu_package_power is not None:
                self.tiles["cpu"].set_value(metrics.cpu_package_power, "Intel RAPL package-0")
            else:
                restricted = self.hub.system.rapl.restricted
                self.tiles["cpu"].set_text("Restricted" if restricted else "Unavailable",
                                           "Kernel limits RAPL to root" if restricted else "No RAPL interface")
            self.tiles["cpu_temperature"].set_value(metrics.cpu_temperature, "Package sensor")
            self.tiles["frequency"].set_value(metrics.cpu_frequency_mhz / 1000 if metrics.cpu_frequency_mhz else None, "Average across cores")
            if metrics.load_average:
                self.tiles["load"].set_value(metrics.load_average[0], f"5 min {metrics.load_average[1]:.2f} · 15 min {metrics.load_average[2]:.2f}")
            self.tiles["brightness"].set_value(metrics.brightness_percent, "Built-in display")
        self.power_chart.set_points(self.hub.live_points("power"))
        self.voltage_chart.set_points(self.hub.live_points("voltage"))
        self.current_chart.set_points(self.hub.live_points("current"))
        self.cpu_chart.set_points(self.hub.live_points("cpu_power"))
        self.update_statistics()

    def update_statistics(self):
        today = self.hub.statistics_day
        week = self.hub.statistics_week
        if not week:
            return
        self.statistic_tiles["today_energy"].set_value(today.energy_discharged if today else None, "Drawn from battery")
        self.statistic_tiles["week_energy"].set_value(week.energy_discharged, f"{formatting.duration_seconds(week.battery_seconds)} on battery")
        self.statistic_tiles["discharge_rate"].set_value(week.average_discharge_rate, "While on battery")
        self.statistic_tiles["charge_rate"].set_value(week.average_charge_rate, "While charging")
        share = week.battery_share
        if share is None:
            self.share_bar.set_visible(False)
            return
        self.share_bar.set_visible(True)
        self.battery_share_label.set_text(f"On battery {share * 100:.0f}% · {formatting.duration_seconds(week.battery_seconds)}")
        self.ac_share_label.set_text(f"On AC {(1 - share) * 100:.0f}% · {formatting.duration_seconds(week.ac_seconds)}")
        self.share_bar.set_fraction(share)

    def on_processes(self, hub):
        usages = hub.processes
        snapshot = hub.snapshot
        metrics = hub.metrics
        reference = None
        source = None
        if metrics and metrics.cpu_package_power:
            reference, source = metrics.cpu_package_power, "CPU package power"
        elif snapshot and snapshot.battery and snapshot.battery.is_discharging:
            reference, source = snapshot.battery.power, "battery drain"
        self.process_hint.set_text(f"Share of CPU time. Watts estimated from {source}." if source else "Share of CPU time. Unplug to see watt estimates.")
        while len(self.process_rows) < len(usages):
            row = ProcessRow()
            self.process_rows.append(row)
            self.process_list.append(row)
        for index, row in enumerate(self.process_rows):
            if index < len(usages):
                row.set_visible(True)
                row.update(usages[index], reference * usages[index].share if reference else None)
            else:
                row.set_visible(False)
