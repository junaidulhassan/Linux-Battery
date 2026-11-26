from gi.repository import Adw, GLib, Gtk, Pango

from linux_battery.core.formatting import DASH
from linux_battery.widgets.animated_label import AnimatedNumber
from linux_battery.widgets.chart import TimeSeriesChart

STAGGER_DELAY_MS = 45
FADE_DURATION_MS = 420


def label(text="", css=None, xalign=0.0, wrap=False, selectable=False, ellipsize=False):
    widget = Gtk.Label(label=text, xalign=xalign)
    for name in css or ():
        widget.add_css_class(name)
    if wrap:
        widget.set_wrap(True)
        widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if ellipsize:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
    widget.set_selectable(selectable)
    return widget


def box(orientation=Gtk.Orientation.VERTICAL, spacing=0, css=None, margin=0):
    widget = Gtk.Box(orientation=orientation, spacing=spacing)
    for name in css or ():
        widget.add_css_class(name)
    if margin:
        widget.set_margin_top(margin)
        widget.set_margin_bottom(margin)
        widget.set_margin_start(margin)
        widget.set_margin_end(margin)
    return widget


def fade_in(widget, delay=0):
    widget.set_opacity(0.0)
    target = Adw.PropertyAnimationTarget.new(widget, "opacity")
    animation = Adw.TimedAnimation.new(widget, 0.0, 1.0, FADE_DURATION_MS, target)
    animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)

    def start():
        animation.play()
        return GLib.SOURCE_REMOVE

    if delay:
        GLib.timeout_add(delay, start)
    else:
        animation.play()
    return animation


def stagger(widgets):
    for index, widget in enumerate(widgets):
        fade_in(widget, index * STAGGER_DELAY_MS)


def scrolled_page(child, maximum_width=1180):
    clamp = Adw.Clamp(maximum_size=maximum_width, tightening_threshold=maximum_width - 200)
    clamp.set_child(child)
    scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
    scroller.set_child(clamp)
    scroller.set_vexpand(True)
    return scroller


def flow_grid(minimum=2, maximum=4, spacing=12):
    flow = Gtk.FlowBox(homogeneous=True, selection_mode=Gtk.SelectionMode.NONE)
    flow.set_min_children_per_line(minimum)
    flow.set_max_children_per_line(maximum)
    flow.set_row_spacing(spacing)
    flow.set_column_spacing(spacing)
    flow.add_css_class("tile-grid")
    return flow


def flow_append(flow, widget):
    flow.append(widget)
    child = widget.get_parent()
    child.set_focusable(False)
    return child


class StatTile(Gtk.Box):
    __gtype_name__ = "LinuxBatteryStatTile"

    def __init__(self, title, icon_name, unit="", digits=1, tone=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("card")
        self.add_css_class("stat-tile")
        if tone:
            self.add_css_class(f"tone-{tone}")
        header = box(Gtk.Orientation.HORIZONTAL, 8)
        icon = Gtk.Image.new_from_icon_name(icon_name)
        icon.add_css_class("stat-icon")
        header.append(icon)
        header.append(label(title, ["stat-title"], ellipsize=True))
        self.append(header)
        self.value = AnimatedNumber(digits=digits, unit=unit, xalign=0.0)
        self.value.add_css_class("stat-value")
        self.text_value = label(DASH, ["stat-value"], ellipsize=True)
        self.text_value.set_visible(False)
        self.append(self.value)
        self.append(self.text_value)
        self.caption = label("", ["stat-caption"], ellipsize=True)
        self.append(self.caption)

    def set_value(self, value, caption=None):
        self.value.set_visible(True)
        self.text_value.set_visible(False)
        self.value.set_value(value)
        if caption is not None:
            self.caption.set_text(caption)

    def set_text(self, text, caption=None):
        self.value.set_visible(False)
        self.text_value.set_visible(True)
        self.text_value.set_text(text)
        if caption is not None:
            self.caption.set_text(caption)


class ChartCard(Gtk.Box):
    __gtype_name__ = "LinuxBatteryChartCard"

    def __init__(self, title, unit, color, digits=1, height=200, **chart_options):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class("card")
        self.add_css_class("chart-card")
        header = box(Gtk.Orientation.HORIZONTAL, 8)
        swatch = Gtk.Box()
        swatch.add_css_class("swatch")
        swatch.add_css_class(f"swatch-{color}")
        swatch.set_valign(Gtk.Align.CENTER)
        header.append(swatch)
        header.append(label(title, ["heading"], ellipsize=True))
        spacer = Gtk.Box(hexpand=True)
        header.append(spacer)
        self.current = AnimatedNumber(digits=digits, unit=unit)
        self.current.add_css_class("chart-current")
        header.append(self.current)
        self.append(header)
        self.chart = TimeSeriesChart(unit, color=color, digits=digits, height=height, **chart_options)
        self.append(self.chart)

    def set_points(self, points, reveal=False, current=None):
        self.chart.set_points(points, reveal)
        if current is None and points:
            current = points[-1][1]
        self.current.set_value(current)


class InfoRow(Adw.ActionRow):
    __gtype_name__ = "LinuxBatteryInfoRow"

    def __init__(self, title, subtitle=None, icon_name=None):
        super().__init__(title=title)
        if subtitle:
            self.set_subtitle(subtitle)
        if icon_name:
            self.add_prefix(Gtk.Image.new_from_icon_name(icon_name))
        self.value_label = label(DASH, ["numeric", "row-value"], xalign=1.0, selectable=True)
        self.value_label.set_valign(Gtk.Align.CENTER)
        self.add_suffix(self.value_label)

    def set_value(self, text):
        text = DASH if text in (None, "") else str(text)
        if self.value_label.get_text() != text:
            self.value_label.set_text(text)


class LevelRow(InfoRow):
    __gtype_name__ = "LinuxBatteryLevelRow"

    def __init__(self, title, subtitle=None, low=20, high=40):
        super().__init__(title, subtitle)
        self.level = Gtk.LevelBar(min_value=0, max_value=100)
        self.level.set_size_request(140, -1)
        self.level.set_valign(Gtk.Align.CENTER)
        self.level.add_offset_value("low", low)
        self.level.add_offset_value("high", high)
        self.level.add_offset_value("full", 100)
        self.add_suffix(self.level)
        self.level_target = Adw.PropertyAnimationTarget.new(self.level, "value")
        self.animation = Adw.TimedAnimation.new(self.level, 0, 0, 800, self.level_target)
        self.animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)

    def set_level(self, value, text):
        self.set_value(text)
        if value is None:
            return
        value = max(0.0, min(100.0, value))
        if abs(self.level.get_value() - value) < 0.05:
            return
        self.animation.set_value_from(self.level.get_value())
        self.animation.set_value_to(value)
        self.animation.reset()
        self.animation.play()


class Segmented(Gtk.Box):
    __gtype_name__ = "LinuxBatterySegmented"

    def __init__(self, options, active, on_change):
        super().__init__()
        self.on_change = on_change
        self.suppress = False
        self.buttons = {}
        if hasattr(Adw, "ToggleGroup"):
            self.group = Adw.ToggleGroup()
            for name, title, icon in options:
                toggle = Adw.Toggle(name=name, label=title)
                if icon:
                    toggle.set_icon_name(icon)
                    toggle.set_label(title)
                self.group.add(toggle)
            self.group.set_active_name(active)
            self.group.connect("notify::active-name", self.on_group_changed)
            self.append(self.group)
        else:
            self.group = None
            self.add_css_class("linked")
            first = None
            for name, title, icon in options:
                button = Gtk.ToggleButton(label=title)
                if first:
                    button.set_group(first)
                first = first or button
                button.set_active(name == active)
                button.connect("toggled", self.on_button_toggled, name)
                self.buttons[name] = button
                self.append(button)

    def on_group_changed(self, group, _):
        if not self.suppress:
            self.on_change(group.get_active_name())

    def on_button_toggled(self, button, name):
        if button.get_active() and not self.suppress:
            self.on_change(name)

    def set_active(self, name):
        self.suppress = True
        if self.group:
            self.group.set_active_name(name)
        elif name in self.buttons:
            self.buttons[name].set_active(True)
        self.suppress = False


def wrap_box(spacing=6):
    if hasattr(Adw, "WrapBox"):
        return Adw.WrapBox(child_spacing=spacing, line_spacing=spacing)
    return Gtk.Box(spacing=spacing)


def pill(text, tone="neutral"):
    widget = label(text, ["pill", f"pill-{tone}"])
    widget.set_valign(Gtk.Align.CENTER)
    return widget


def set_pill(widget, text, tone):
    widget.set_text(text)
    for name in ("success", "warning", "error", "neutral", "accent"):
        widget.remove_css_class(f"pill-{name}")
    widget.add_css_class(f"pill-{tone}")
