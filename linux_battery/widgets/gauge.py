import math

from gi.repository import Adw, Gsk, Gtk, Pango

from linux_battery.widgets import theme
from linux_battery.widgets.drawing import (
    arc_path, color_stop, draw_layout, point, rect, stroke, text_layout,
)

START_ANGLE = 135
SWEEP = 270
TICK_COUNT = 11


class BatteryGauge(Gtk.Widget):
    __gtype_name__ = "LinuxBatteryGauge"

    def __init__(self, size=232):
        super().__init__()
        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.displayed = 0.0
        self.origin = 0.0
        self.target = None
        self.limit = None
        self.charging = False
        self.caption = ""
        self.pulse = 0.0
        self.value_animation = Adw.TimedAnimation.new(self, 0.0, 1.0, 1100, Adw.CallbackAnimationTarget.new(self.on_value_frame))
        self.value_animation.set_easing(Adw.Easing.EASE_OUT_EXPO)
        self.pulse_animation = Adw.TimedAnimation.new(self, 0.0, 1.0, 2600, Adw.CallbackAnimationTarget.new(self.on_pulse_frame))
        self.pulse_animation.set_repeat_count(0)
        self.pulse_animation.set_easing(Adw.Easing.LINEAR)
        self.connect("map", lambda *_: self.update_pulse())
        self.connect("unmap", lambda *_: self.pulse_animation.pause())
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.queue_draw())

    def set_state(self, percent, charging, caption, limit=None):
        self.caption = caption
        self.limit = limit
        changed_charging = charging != self.charging
        self.charging = charging
        if percent is not None and percent != self.target:
            self.origin = self.displayed
            self.target = percent
            self.value_animation.reset()
            self.value_animation.play()
        if changed_charging:
            self.update_pulse()
        self.queue_draw()

    def update_pulse(self):
        if self.charging and self.get_mapped():
            if self.pulse_animation.get_state() != Adw.AnimationState.PLAYING:
                self.pulse_animation.play() if self.pulse_animation.get_state() == Adw.AnimationState.IDLE else self.pulse_animation.resume()
        else:
            self.pulse_animation.pause()
            self.pulse = 0.0

    def on_value_frame(self, progress):
        if self.target is not None:
            self.displayed = self.origin + (self.target - self.origin) * progress
        self.queue_draw()

    def on_pulse_frame(self, progress):
        self.pulse = progress
        self.queue_draw()

    def do_snapshot(self, snapshot):
        width, height = self.get_width(), self.get_height()
        size = min(width, height)
        center_x, center_y = width / 2, height / 2 + size * 0.03
        thickness = max(10.0, size * 0.065)
        radius = size / 2 - thickness - 6
        foreground = self.get_color()
        tone = "success" if self.charging else theme.level_tone(self.target)
        main_color = theme.status_color(tone)

        for index in range(TICK_COUNT):
            angle = math.radians(START_ANGLE + SWEEP * index / (TICK_COUNT - 1))
            inner = radius + thickness / 2 + 4
            outer = inner + (5 if index % 5 == 0 else 3)
            builder = Gsk.PathBuilder.new()
            builder.move_to(center_x + inner * math.cos(angle), center_y + inner * math.sin(angle))
            builder.line_to(center_x + outer * math.cos(angle), center_y + outer * math.sin(angle))
            snapshot.append_stroke(builder.to_path(), stroke(1.5), theme.with_alpha(foreground, 0.25))

        snapshot.append_stroke(arc_path(center_x, center_y, radius, START_ANGLE, SWEEP), stroke(thickness), theme.with_alpha(foreground, 0.09))

        fraction = max(0.0, min(1.0, self.displayed / 100))
        if fraction > 0.004:
            value_path = arc_path(center_x, center_y, radius, START_ANGLE, SWEEP * fraction)
            if self.charging:
                glow = 0.12 + 0.18 * (0.5 - 0.5 * math.cos(self.pulse * 2 * math.pi))
                snapshot.append_stroke(value_path, stroke(thickness + 10), theme.with_alpha(main_color, glow))
            bounds = rect(center_x - radius - thickness, center_y - radius - thickness, (radius + thickness) * 2, (radius + thickness) * 2)
            snapshot.push_stroke(value_path, stroke(thickness))
            snapshot.append_conic_gradient(
                bounds, point(center_x, center_y), START_ANGLE + 90,
                [color_stop(0.0, theme.with_alpha(main_color, 0.55)), color_stop(0.75, main_color), color_stop(1.0, main_color)],
            )
            snapshot.pop()

        if self.limit and 0 < self.limit < 100:
            angle = math.radians(START_ANGLE + SWEEP * self.limit / 100)
            inner, outer = radius - thickness / 2 - 3, radius + thickness / 2 + 3
            builder = Gsk.PathBuilder.new()
            builder.move_to(center_x + inner * math.cos(angle), center_y + inner * math.sin(angle))
            builder.line_to(center_x + outer * math.cos(angle), center_y + outer * math.sin(angle))
            snapshot.append_stroke(builder.to_path(), stroke(3), theme.with_alpha(foreground, 0.7))

        value_text = "—" if self.target is None else f"{round(self.displayed)}"
        number = text_layout(self, value_text, size * 0.19, Pango.Weight.HEAVY)
        number_width, number_height = number.get_pixel_size()
        unit = text_layout(self, "%", size * 0.075, Pango.Weight.BOLD)
        unit_width, unit_height = unit.get_pixel_size()
        total_width = number_width + unit_width + 2
        top = center_y - number_height / 2 - size * 0.05
        draw_layout(snapshot, number, center_x - total_width / 2, top, foreground)
        draw_layout(snapshot, unit, center_x - total_width / 2 + number_width + 2, top + number_height - unit_height - size * 0.03, theme.with_alpha(foreground, 0.7))

        caption = text_layout(self, self.caption, size * 0.052, Pango.Weight.SEMIBOLD, tabular=False)
        caption_width, _ = caption.get_pixel_size()
        draw_layout(snapshot, caption, center_x - caption_width / 2, top + number_height + 2, theme.with_alpha(foreground, 0.65))
