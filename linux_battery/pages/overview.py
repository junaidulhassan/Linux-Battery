from gi.repository import Gtk

from linux_battery.core import formatting
from linux_battery.core.analytics import battery_state_title, charging_speed
from linux_battery.data_hub import LIVE_WINDOW_SECONDS
from linux_battery.pages.base import Page
from linux_battery.widgets.components import (
    ChartCard, StatTile, box, flow_append, flow_grid, label, pill, scrolled_page, set_pill, wrap_box,
)
from linux_battery.widgets.gauge import BatteryGauge

PROFILE_TITLES = {"power-saver": "Power Saver", "balanced": "Balanced", "performance": "Performance"}


class OverviewPage(Page):
    __gtype_name__ = "LinuxBatteryOverviewPage"

    def __init__(self, hub, toast):
        super().__init__(hub, toast)
        content = box(spacing=18, css=["page-content"])
        self.append(scrolled_page(content))

        self.hero = box(Gtk.Orientation.HORIZONTAL, 28, css=["card", "hero"])
        self.gauge = BatteryGauge()
        self.hero.append(self.gauge)
        info = box(spacing=10)
        info.set_valign(Gtk.Align.CENTER)
        info.set_hexpand(True)
        self.title = label("Reading battery…", ["hero-title"], wrap=True)
        self.subtitle = label("", ["hero-subtitle"], wrap=True)
        info.append(self.title)
        info.append(self.subtitle)
        self.health_pill = pill("Health", "neutral")
        self.source_pill = pill("Power", "neutral")
        self.profile_pill = pill("Profile", "neutral")
        self.limit_pill = pill("Limit", "accent")
        pills = wrap_box()
        for widget in (self.health_pill, self.source_pill, self.limit_pill, self.profile_pill):
            pills.append(widget)
        info.append(pills)
        details = Gtk.Grid(column_spacing=24, row_spacing=6, margin_top=6)
        self.detail_labels = {}
        for index, name in enumerate(("Energy", "Rate", "Charger", "Device")):
            details.attach(label(name, ["hero-detail"]), (index % 2) * 2, index // 2, 1, 1)
            value = label(formatting.DASH, ["numeric", "row-value"], ellipsize=True)
            value.set_hexpand(True)
            self.detail_labels[name] = value
            details.attach(value, (index % 2) * 2 + 1, index // 2, 1, 1)
        info.append(details)
        self.hero.append(info)
        content.append(self.hero)

        tiles = flow_grid(2, 4)
        self.tiles = {
            "power": StatTile("Power draw", "power-profile-balanced-symbolic", "W", 2, "accent"),
            "time": StatTile("Time remaining", "document-open-recent-symbolic"),
            "health": StatTile("Battery health", "battery-level-80-symbolic", "%", 1, "accent"),
            "capacity": StatTile("Full capacity", "battery-full-symbolic", "Wh", 1),
            "voltage": StatTile("Voltage", "thunderbolt-symbolic", "V", 3),
            "current": StatTile("Current", "thunderbolt-symbolic", "A", 3),
            "temperature": StatTile("Temperature", "weather-clear-symbolic", "°C", 1),
            "cycles": StatTile("Charge cycles", "view-refresh-symbolic", "", 0),
        }
        for tile in self.tiles.values():
            flow_append(tiles, tile)
        content.append(tiles)

        charts = flow_grid(1, 2)
        self.percent_chart = ChartCard("Charge level · last 30 min", "%", "blue", 0, floor=0, ceiling=100, live_window=LIVE_WINDOW_SECONDS, min_span=10)
        self.power_chart = ChartCard("Power draw · last 30 min", "W", "orange", 2, floor=0, live_window=LIVE_WINDOW_SECONDS, min_span=2)
        flow_append(charts, self.percent_chart)
        flow_append(charts, self.power_chart)
        content.append(charts)

        insight = box(Gtk.Orientation.HORIZONTAL, 24, css=["card", "score-card"])
        score_column = box(spacing=2)
        score_column.set_valign(Gtk.Align.CENTER)
        score_column.append(label("Health score", ["stat-title"]))
        self.score = label(formatting.DASH, ["score-value"])
        score_column.append(self.score)
        self.grade = pill("Unknown", "neutral")
        self.grade.set_halign(Gtk.Align.START)
        score_column.append(self.grade)
        insight.append(score_column)
        separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        insight.append(separator)
        self.insight_column = box(spacing=8)
        self.insight_column.set_hexpand(True)
        self.insight_column.append(label("Insights", ["section-title"]))
        self.factor_box = box(spacing=4)
        self.tip_box = box(spacing=4)
        self.insight_column.append(self.factor_box)
        self.insight_column.append(self.tip_box)
        insight.append(self.insight_column)
        self.insight = insight
        self.insight_separator = separator
        content.append(insight)
        self.rendered_tips = None

        self.entrance_targets = [self.hero, tiles, charts, insight]
        hub.connect("profile-changed", lambda *_: self.refresh() if self.get_mapped() and hub.snapshot else None)

    def narrow_setters(self):
        return [
            (self.hero, "orientation", Gtk.Orientation.VERTICAL),
            (self.insight, "orientation", Gtk.Orientation.VERTICAL),
            (self.insight_separator, "visible", False),
        ]

    def refresh(self):
        snapshot = self.hub.snapshot
        battery = snapshot.battery
        assessment = self.hub.assessment
        metrics = self.hub.metrics
        if not battery:
            self.title.set_text("No battery detected")
            self.subtitle.set_text("This system is running on mains power only.")
            return
        charging = battery.is_charging
        self.gauge.set_state(battery.percent, charging, battery.status, battery.charge_end_threshold)
        self.title.set_text(battery_state_title(battery, snapshot.ac_online))
        self.subtitle.set_text(self.describe_time(battery, snapshot.ac_online))

        if assessment and assessment.score is not None:
            set_pill(self.health_pill, f"Health · {assessment.grade}", assessment.tone)
        set_pill(self.source_pill, "On AC power" if snapshot.ac_online else "On battery", "accent" if snapshot.ac_online else "warning")
        if battery.thresholds_supported:
            set_pill(self.limit_pill, f"Limit {battery.charge_start_threshold}–{battery.charge_end_threshold}%", "accent")
        self.limit_pill.set_visible(battery.thresholds_supported)
        profile = self.hub.power_profile
        self.profile_pill.set_visible(bool(profile))
        if profile:
            set_pill(self.profile_pill, PROFILE_TITLES.get(profile, profile), "neutral")

        self.detail_labels["Energy"].set_text(f"{formatting.number(battery.energy_now, 1)} / {formatting.number(battery.energy_full, 1, 'Wh')}")
        speed = charging_speed(battery.power) if charging else None
        rate = formatting.number(battery.power, 2, "W")
        self.detail_labels["Rate"].set_text(f"{rate} · {speed}" if speed else rate)
        adapters = snapshot.active_adapters
        self.detail_labels["Charger"].set_text(", ".join(adapter.display_name for adapter in adapters) or "Not connected")
        self.detail_labels["Device"].set_text(" ".join(filter(None, [battery.manufacturer, battery.model])) or battery.name)

        self.tiles["power"].set_value(battery.power, "Charging" if charging else "Discharging" if battery.is_discharging else "Idle")
        if battery.hours_to_empty:
            self.tiles["time"].set_text(formatting.duration_hours(battery.hours_to_empty), "Until empty")
        elif battery.hours_to_full:
            self.tiles["time"].set_text(formatting.duration_hours(battery.hours_to_full), f"Until {battery.charge_end_threshold or 100}%")
        else:
            self.tiles["time"].set_text("Plugged in" if snapshot.ac_online else formatting.DASH, battery.status)
        self.tiles["health"].set_value(battery.health_percent, f"Wear {formatting.number(battery.wear_percent, 1, '%')}")
        self.tiles["capacity"].set_value(battery.energy_full, f"Design {formatting.number(battery.energy_full_design, 1, 'Wh')}")
        self.tiles["voltage"].set_value(battery.voltage, f"Design {formatting.number(battery.voltage_design, 2, 'V')}")
        self.tiles["current"].set_value(battery.current, "Into battery" if charging else "From battery" if battery.is_discharging else "Idle")
        if battery.temperature is not None:
            self.tiles["temperature"].set_value(battery.temperature, "Battery")
        else:
            self.tiles["temperature"].set_value(metrics.cpu_temperature if metrics else None, "CPU package (no battery sensor)")
        if battery.cycle_count:
            self.tiles["cycles"].set_value(battery.cycle_count, f"≈{battery.cycle_count / 10:.0f}% of rated life")
        else:
            self.tiles["cycles"].set_text("N/A", "Not reported by firmware")

        self.percent_chart.set_points(self.hub.live_points("percent"))
        self.power_chart.set_points(self.hub.live_points("power"))
        self.update_insights(assessment)

    def describe_time(self, battery, ac_online):
        if battery.hours_to_empty:
            return f"{formatting.duration_hours(battery.hours_to_empty)} remaining at {formatting.number(battery.power, 1, 'W')}"
        if battery.hours_to_full:
            return f"{formatting.duration_hours(battery.hours_to_full)} until {battery.charge_end_threshold or 100}%"
        if ac_online and battery.thresholds_supported:
            return f"Holding charge. Charging resumes below {battery.charge_start_threshold}%."
        if ac_online:
            return "Connected to power"
        return "Idle"

    def update_insights(self, assessment):
        if not assessment:
            return
        self.score.set_text(f"{assessment.score:.0f}" if assessment.score is not None else formatting.DASH)
        set_pill(self.grade, assessment.grade, assessment.tone)
        signature = (tuple((factor.label, round(factor.score)) for factor in assessment.factors), tuple(assessment.tips))
        if signature == self.rendered_tips:
            return
        self.rendered_tips = signature
        for container in (self.factor_box, self.tip_box):
            while child := container.get_first_child():
                container.remove(child)
        for factor in assessment.factors:
            row = box(Gtk.Orientation.HORIZONTAL, 10)
            name = label(factor.label, ["row-value"])
            name.set_size_request(96, -1)
            row.append(name)
            bar = Gtk.LevelBar(min_value=0, max_value=100, value=factor.score)
            bar.add_offset_value("low", 50)
            bar.add_offset_value("high", 75)
            bar.add_offset_value("full", 100)
            bar.set_hexpand(True)
            bar.set_valign(Gtk.Align.CENTER)
            row.append(bar)
            detail = label(factor.detail, ["section-caption"], ellipsize=True)
            detail.set_size_request(220, -1)
            row.append(detail)
            self.factor_box.append(row)
        for icon_name, text in assessment.tips:
            row = box(Gtk.Orientation.HORIZONTAL, 10, css=["tip-row"])
            icon = Gtk.Image.new_from_icon_name(icon_name)
            icon.set_valign(Gtk.Align.START)
            row.append(icon)
            row.append(label(text, wrap=True))
            self.tip_box.append(row)
