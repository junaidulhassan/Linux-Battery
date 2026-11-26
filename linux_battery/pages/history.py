import threading
import time

from gi.repository import Gio, GLib, Gtk

from linux_battery.core import formatting
from linux_battery.pages.base import Page
from linux_battery.widgets.components import (
    ChartCard, Segmented, StatTile, box, flow_append, flow_grid, label, scrolled_page,
)

RANGES = (
    ("hour", "1 h", None, 3600),
    ("day", "24 h", None, 86400),
    ("week", "7 d", None, 7 * 86400),
    ("month", "30 d", None, 30 * 86400),
    ("all", "All", None, None),
)
RELOAD_SECONDS = 60
EVENT_TITLES = {"plugged": "Charger connected", "unplugged": "Charger disconnected", "status": "Status changed"}


class HistoryPage(Page):
    __gtype_name__ = "LinuxBatteryHistoryPage"

    def __init__(self, hub, toast):
        super().__init__(hub, toast)
        self.range_name = "day"
        self.loaded_at = 0
        self.loading = False
        content = box(spacing=18, css=["page-content"])
        self.append(scrolled_page(content))

        toolbar = box(Gtk.Orientation.HORIZONTAL, 12)
        titles = box(spacing=2)
        titles.set_hexpand(True)
        titles.append(label("Battery history", ["section-title"]))
        self.range_caption = label("", ["section-caption"])
        titles.append(self.range_caption)
        toolbar.append(titles)
        self.selector = Segmented([(name, title, icon) for name, title, icon, _ in RANGES], self.range_name, self.on_range)
        self.selector.set_valign(Gtk.Align.CENTER)
        toolbar.append(self.selector)
        export = Gtk.MenuButton(icon_name="document-save-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Export")
        menu = Gtk.PopoverMenu.new_from_model(self.export_menu())
        export.set_popover(menu)
        toolbar.append(export)
        self.toolbar = toolbar
        content.append(toolbar)

        summary = flow_grid(2, 4)
        self.tiles = {
            "battery_time": StatTile("Time on battery", "battery-level-80-symbolic"),
            "discharged": StatTile("Energy discharged", "power-profile-balanced-symbolic", "Wh", 1),
            "drain": StatTile("Average drain", "power-profile-balanced-symbolic", "W", 1),
            "lowest": StatTile("Lowest level", "battery-level-80-symbolic", "%", 0),
        }
        for tile in self.tiles.values():
            flow_append(summary, tile)
        content.append(summary)

        hint = label("Scroll to zoom · drag to pan · double-click to reset", ["section-caption"])
        content.append(hint)
        charts = flow_grid(1, 2)
        self.charts = {
            "percent": ChartCard("Charge level", "%", "blue", 0, height=220, floor=0, ceiling=100, interactive=True, min_span=10,
                                 empty_text="No history recorded for this range yet"),
            "power": ChartCard("Power draw", "W", "orange", 2, height=220, floor=0, interactive=True, min_span=2,
                               empty_text="No history recorded for this range yet"),
            "voltage": ChartCard("Voltage", "V", "purple", 3, height=220, interactive=True, min_span=0.2,
                                 empty_text="Voltage is recorded from the first launch onward"),
            "temperature": ChartCard("Battery temperature", "°C", "red", 1, height=220, interactive=True, min_span=4,
                                     empty_text="This battery has no temperature sensor"),
        }
        for chart in self.charts.values():
            flow_append(charts, chart)
        content.append(charts)

        content.append(label("Capacity health trend", ["section-title"]))
        self.capacity_chart = ChartCard("Full-charge capacity, % of design", "%", "green", 1, height=200, interactive=True, min_span=4,
                                        empty_text="Recorded once a day. The trend appears after a few days.")
        content.append(self.capacity_chart)

        content.append(label("Recent events", ["section-title"]))
        self.events = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.events.add_css_class("boxed-list")
        content.append(self.events)

        self.entrance_targets = [toolbar, summary, charts, self.capacity_chart, self.events]

    def export_menu(self):
        menu = Gio.Menu()
        menu.append("Export as CSV…", "app.export-csv")
        menu.append("Export as JSON…", "app.export-json")
        menu.append("Battery report (HTML)…", "app.report")
        return menu

    def narrow_setters(self):
        return [(self.toolbar, "orientation", Gtk.Orientation.VERTICAL)]

    def on_range(self, name):
        self.range_name = name
        self.load(reveal=True)

    def refresh(self):
        if time.time() - self.loaded_at > RELOAD_SECONDS:
            self.load(reveal=self.loaded_at == 0)

    def load(self, reveal=False):
        if self.loading:
            return
        self.loading = True
        self.loaded_at = time.time()
        span = next(seconds for name, _, _, seconds in RANGES if name == self.range_name)
        threading.Thread(target=self.query, args=(span, reveal), daemon=True).start()

    def query(self, span, reveal):
        store = self.hub.store
        now = time.time()
        since = now - span if span else (store.first_timestamp() or now - 3600)
        series = store.series(since, now, 800)
        statistics = store.statistics(since)
        capacity = []
        for day, full, design, _ in store.capacity_trend():
            if full and design:
                capacity.append((time.mktime(time.strptime(day, "%Y-%m-%d")) + 43200, full / design * 100))
        events = store.events(since, limit=25)
        GLib.idle_add(self.apply, since, now, series, statistics, capacity, events, reveal)

    def apply(self, since, now, series, statistics, capacity, events, reveal):
        self.loading = False
        self.range_caption.set_text(f"{formatting.full_timestamp(since)} – now · {statistics.sample_count:,} samples")
        for key, card in self.charts.items():
            card.chart.set_domain(since, now)
            card.set_points(series[key], reveal=reveal)
        self.charts["temperature"].get_parent().set_visible(bool(series["temperature"]))
        self.capacity_chart.set_points(capacity, reveal=reveal)
        self.tiles["battery_time"].set_text(formatting.duration_seconds(statistics.battery_seconds),
                                            f"{statistics.battery_share * 100:.0f}% of the time" if statistics.battery_share is not None else "")
        self.tiles["discharged"].set_value(statistics.energy_discharged, f"Charged {formatting.number(statistics.energy_charged, 1, 'Wh')}")
        self.tiles["drain"].set_value(statistics.average_discharge_rate, "While on battery")
        self.tiles["lowest"].set_value(statistics.lowest_percent, f"Highest {formatting.number(statistics.highest_percent, 0, '%')}")
        while child := self.events.get_first_child():
            self.events.remove(child)
        if not events:
            self.events.append(Gtk.Label(label="No events in this range", margin_top=14, margin_bottom=14, css_classes=["dim-label"]))
        for timestamp, kind, detail in events:
            title = EVENT_TITLES.get(kind, kind)
            if kind == "status" and detail:
                title = f"Status: {detail}"
            row = Gtk.Box(spacing=12, margin_top=10, margin_bottom=10, margin_start=14, margin_end=14)
            dot = Gtk.Box(valign=Gtk.Align.CENTER, css_classes=["event-dot", f"event-{kind}"])
            row.append(dot)
            row.append(label(title, ["row-value"], ellipsize=True))
            if kind != "status" and detail:
                row.append(label(detail, ["dim-label"], ellipsize=True))
            spacer = Gtk.Box(hexpand=True)
            row.append(spacer)
            row.append(label(formatting.full_timestamp(timestamp), ["numeric", "dim-label"]))
            self.events.append(row)
        return GLib.SOURCE_REMOVE
