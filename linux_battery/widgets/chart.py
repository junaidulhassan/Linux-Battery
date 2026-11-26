import bisect
import math
import time

from gi.repository import Adw, Gdk, Gsk, Gtk, Pango

from linux_battery.core import formatting
from linux_battery.widgets import theme
from linux_battery.widgets.drawing import (
    circle_path, color_stop, draw_layout, point, rect, rounded_rect_path, stroke, text_layout,
)

LEFT_MARGIN = 46
RIGHT_MARGIN = 12
TOP_MARGIN = 12
BOTTOM_MARGIN = 24
TIME_STEPS = (60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800, 2592000)
MINIMUM_ZOOM_SECONDS = 120


def nice_ticks(low, high, count=4):
    if high - low < 1e-9:
        padding = abs(high) * 0.1 or 1.0
        low, high = low - padding, high + padding
    raw_step = (high - low) / count
    magnitude = 10 ** math.floor(math.log10(raw_step))
    residual = raw_step / magnitude
    for factor in (1, 2, 2.5, 5, 10):
        if residual <= factor:
            step = factor * magnitude
            break
    start = math.floor(low / step + 1e-9) * step
    end = math.ceil(high / step - 1e-9) * step
    ticks = [start + index * step for index in range(int(round((end - start) / step)) + 1)]
    return start, end, ticks, step


def tick_digits(step):
    if step >= 1:
        return 0
    return min(4, max(0, -math.floor(math.log10(step) + 1e-9)))


def time_ticks(start, end, width):
    span = max(end - start, 1)
    maximum = max(2, int(width / 90))
    step = next((candidate for candidate in TIME_STEPS if span / candidate <= maximum), TIME_STEPS[-1])
    offset = time.localtime(start).tm_gmtoff
    first = math.ceil((start + offset) / step) * step - offset
    ticks = []
    value = first
    while value <= end:
        ticks.append(value)
        value += step
    return ticks, span


class TimeSeriesChart(Gtk.Widget):
    __gtype_name__ = "LinuxBatteryChart"

    def __init__(self, unit, color="blue", digits=1, floor=None, ceiling=None, live_window=None,
                 interactive=False, height=190, empty_text="Collecting data…", min_span=None):
        super().__init__()
        self.unit = unit
        self.color_name = color
        self.digits = digits
        self.floor = floor
        self.ceiling = ceiling
        self.live_window = live_window
        self.interactive = interactive
        self.empty_text = empty_text
        self.min_span = min_span
        self.domain = None
        self.points = []
        self.times = []
        self.view = None
        self.view_origin = None
        self.view_target = None
        self.displayed_end = None
        self.glide_origin = None
        self.glide_target = None
        self.y_range = None
        self.y_origin = None
        self.y_target = None
        self.reveal = 0.0
        self.hover = None
        self.drag_view = None
        self.set_size_request(120, height)
        self.set_hexpand(True)
        self.set_focusable(False)
        self.set_cursor(Gdk.Cursor.new_from_name("crosshair") if interactive else None)

        self.reveal_animation = self.make_animation(900, Adw.Easing.EASE_OUT_CUBIC, self.on_reveal_frame)
        self.glide_animation = self.make_animation(700, Adw.Easing.EASE_OUT_CUBIC, self.on_glide_frame)
        self.y_animation = self.make_animation(450, Adw.Easing.EASE_OUT_CUBIC, self.on_y_frame)
        self.view_animation = self.make_animation(220, Adw.Easing.EASE_OUT_CUBIC, self.on_view_frame)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.on_motion)
        motion.connect("leave", self.on_leave)
        self.add_controller(motion)
        if interactive:
            scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
            scroll.connect("scroll", self.on_scroll)
            self.add_controller(scroll)
            drag = Gtk.GestureDrag()
            drag.connect("drag-begin", self.on_drag_begin)
            drag.connect("drag-update", self.on_drag_update)
            drag.connect("drag-end", lambda *_: setattr(self, "drag_view", None))
            self.add_controller(drag)
            click = Gtk.GestureClick()
            click.connect("pressed", self.on_click)
            self.add_controller(click)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.queue_draw())

    def make_animation(self, duration, easing, callback):
        animation = Adw.TimedAnimation.new(self, 0.0, 1.0, duration, Adw.CallbackAnimationTarget.new(callback))
        animation.set_easing(easing)
        return animation

    def set_points(self, points, reveal=False):
        had_points = bool(self.points)
        self.points = points
        self.times = [timestamp for timestamp, _ in points]
        if not points:
            self.queue_draw()
            return
        if self.live_window:
            new_end = points[-1][0]
            if self.displayed_end is None or not self.get_mapped() or new_end - self.displayed_end > self.live_window / 4:
                self.displayed_end = new_end
            elif new_end > self.displayed_end:
                self.glide_origin = self.displayed_end
                self.glide_target = new_end
                self.glide_animation.reset()
                self.glide_animation.play()
        elif self.view:
            self.view = self.clamp_view(*self.view)
        self.update_y_range(animate=had_points and not reveal)
        if reveal or not had_points:
            self.reveal = 0.0
            self.reveal_animation.reset()
            self.reveal_animation.play()
        self.queue_draw()

    def set_domain(self, start, end):
        self.domain = (start, end)
        self.view = None

    def data_bounds(self):
        if self.domain:
            return self.domain
        if not self.times:
            now = time.time()
            return now - 3600, now
        return self.times[0], self.times[-1]

    def x_range(self):
        if self.live_window:
            end = self.displayed_end if self.displayed_end is not None else self.data_bounds()[1]
            return end - self.live_window, end
        if self.view:
            return self.view
        start, end = self.data_bounds()
        return (start, end) if end > start else (start - 60, start + 60)

    def visible_slice(self, start, end):
        if not self.times:
            return []
        low = max(0, bisect.bisect_left(self.times, start) - 1)
        high = min(len(self.points), bisect.bisect_right(self.times, end) + 1)
        return self.points[low:high]

    def target_y_range(self):
        if self.live_window:
            start, end = self.points[-1][0] - self.live_window, self.points[-1][0]
        elif self.view:
            start, end = self.view
        else:
            start, end = self.data_bounds()
        values = [value for _, value in self.visible_slice(start, end)] or [value for _, value in self.points]
        low, high = min(values), max(values)
        if self.min_span and high - low < self.min_span:
            middle = (high + low) / 2
            low, high = middle - self.min_span / 2, middle + self.min_span / 2
            if self.floor is not None and low < self.floor:
                low, high = self.floor, self.floor + self.min_span
        padding = (high - low) * 0.12 or max(abs(high) * 0.05, 0.5)
        low, high = low - padding, high + padding
        if self.floor is not None:
            low = max(low, self.floor) if min(values) >= self.floor else low
            if min(values) - self.floor < (high - low) * 0.6:
                low = self.floor
        if self.ceiling is not None:
            high = min(high, self.ceiling)
        low, high, _, _ = nice_ticks(low, high)
        return low, high

    def update_y_range(self, animate):
        target = self.target_y_range()
        if self.y_range is None or not animate or not self.get_mapped():
            self.y_range = target
            return
        if target != self.y_target:
            self.y_origin = self.y_range
            self.y_target = target
            self.y_animation.reset()
            self.y_animation.play()

    def on_reveal_frame(self, progress):
        self.reveal = progress
        self.queue_draw()

    def on_glide_frame(self, progress):
        if self.glide_target is not None:
            self.displayed_end = self.glide_origin + (self.glide_target - self.glide_origin) * progress
        self.queue_draw()

    def on_y_frame(self, progress):
        if self.y_target and self.y_origin:
            self.y_range = tuple(origin + (target - origin) * progress for origin, target in zip(self.y_origin, self.y_target))
        self.queue_draw()

    def on_view_frame(self, progress):
        if self.view_target is None:
            return
        origin = self.view_origin or self.x_range()
        if self.view_target == "reset":
            target = self.data_bounds()
        else:
            target = self.view_target
        self.view = tuple(start + (end - start) * progress for start, end in zip(origin, target))
        if progress >= 1.0 and self.view_target == "reset":
            self.view = None
        self.update_y_range(animate=False)
        self.queue_draw()

    def plot_area(self):
        width, height = self.get_width(), self.get_height()
        return LEFT_MARGIN, TOP_MARGIN, max(1, width - LEFT_MARGIN - RIGHT_MARGIN), max(1, height - TOP_MARGIN - BOTTOM_MARGIN)

    def clamp_view(self, start, end):
        data_start, data_end = self.data_bounds()
        span = min(max(end - start, MINIMUM_ZOOM_SECONDS), max(data_end - data_start, MINIMUM_ZOOM_SECONDS))
        start = max(data_start, min(start, data_end - span))
        return start, start + span

    def animate_view_to(self, target):
        self.view_origin = self.x_range()
        self.view_target = target
        self.view_animation.reset()
        self.view_animation.play()

    def on_motion(self, controller, x, y):
        self.hover = (x, y)
        self.queue_draw()

    def on_leave(self, controller):
        self.hover = None
        self.queue_draw()

    def on_scroll(self, controller, dx, dy):
        if not self.points or dy == 0:
            return False
        left, _, plot_width, _ = self.plot_area()
        start, end = self.view_target if isinstance(self.view_target, tuple) and self.view_animation.get_state() == Adw.AnimationState.PLAYING else self.x_range()
        anchor_fraction = 0.5 if not self.hover else min(1, max(0, (self.hover[0] - left) / plot_width))
        anchor = start + (end - start) * anchor_fraction
        factor = 1.25 ** dy
        new_span = (end - start) * factor
        new_start = anchor - new_span * anchor_fraction
        self.animate_view_to(self.clamp_view(new_start, new_start + new_span))
        return True

    def on_drag_begin(self, gesture, x, y):
        self.drag_view = self.x_range()

    def on_drag_update(self, gesture, offset_x, offset_y):
        if not self.drag_view or self.view is None:
            return
        _, _, plot_width, _ = self.plot_area()
        start, end = self.drag_view
        shift = -offset_x / plot_width * (end - start)
        self.view = self.clamp_view(start + shift, end + shift)
        self.update_y_range(animate=False)
        self.queue_draw()

    def on_click(self, gesture, presses, x, y):
        if presses == 2 and self.view is not None:
            self.animate_view_to("reset")

    def format_value(self, value, digits=None):
        return formatting.number(value, self.digits if digits is None else digits, self.unit)

    def build_paths(self, points, start, end, low, high, left, top, plot_width, plot_height):
        span = max(end - start, 1e-6)
        value_span = max(high - low, 1e-9)
        bottom = top + plot_height

        def to_screen(timestamp, value):
            return left + (timestamp - start) / span * plot_width, top + (1 - (value - low) / value_span) * plot_height

        if len(points) > plot_width * 1.5:
            buckets = {}
            for timestamp, value in points:
                column = int((timestamp - start) / span * plot_width)
                total, count, first_time = buckets.get(column, (0.0, 0, timestamp))
                buckets[column] = (total + value, count + 1, first_time)
            points = [(first_time, total / count) for _, (total, count, first_time) in sorted(buckets.items())]

        intervals = sorted(b[0] - a[0] for a, b in zip(points, points[1:]))
        median = intervals[len(intervals) // 2] if intervals else 1
        gap = max(median * 6, 90)
        line_builder = Gsk.PathBuilder.new()
        area_builder = Gsk.PathBuilder.new()
        segment = []
        segments = []
        previous_time = None
        for timestamp, value in points:
            if previous_time is not None and timestamp - previous_time > gap and segment:
                segments.append(segment)
                segment = []
            segment.append(to_screen(timestamp, value))
            previous_time = timestamp
        if segment:
            segments.append(segment)
        for segment in segments:
            if len(segment) == 1:
                line_builder.add_circle(point(*segment[0]), 1.5)
                continue
            line_builder.move_to(*segment[0])
            area_builder.move_to(segment[0][0], bottom)
            area_builder.line_to(*segment[0])
            for x, y in segment[1:]:
                line_builder.line_to(x, y)
                area_builder.line_to(x, y)
            area_builder.line_to(segment[-1][0], bottom)
            area_builder.close()
        return line_builder.to_path(), area_builder.to_path(), to_screen

    def do_snapshot(self, snapshot):
        width, height = self.get_width(), self.get_height()
        left, top, plot_width, plot_height = self.plot_area()
        foreground = self.get_color()
        muted = theme.with_alpha(foreground, 0.55)
        grid_color = theme.with_alpha(foreground, 0.08)
        series = theme.series_color(self.color_name)

        if not self.points:
            layout = text_layout(self, self.empty_text, 10, tabular=False)
            text_width, text_height = layout.get_pixel_size()
            draw_layout(snapshot, layout, (width - text_width) / 2, (height - text_height) / 2, muted)
            return

        start, end = self.x_range()
        low, high = self.y_range or self.target_y_range()
        _, _, ticks, step = nice_ticks(low, high)
        digits = tick_digits(step)
        value_span = max(high - low, 1e-9)
        for tick in ticks:
            if tick < low - 1e-9 or tick > high + 1e-9:
                continue
            y = top + (1 - (tick - low) / value_span) * plot_height
            snapshot.append_color(grid_color, rect(left, round(y), plot_width, 1))
            label = text_layout(self, f"{tick:,.{digits}f}", 8.5)
            label_width, label_height = label.get_pixel_size()
            draw_layout(snapshot, label, left - label_width - 8, y - label_height / 2, muted)
        unit_label = text_layout(self, self.unit, 8, Pango.Weight.BOLD, tabular=False)
        draw_layout(snapshot, unit_label, 4, top - 10 if top > 12 else 0, muted)

        x_ticks, span = time_ticks(start, end, plot_width)
        for tick in x_ticks:
            x = left + (tick - start) / max(end - start, 1e-6) * plot_width
            label = text_layout(self, formatting.clock(tick, span), 8.5)
            label_width, _ = label.get_pixel_size()
            if x - label_width / 2 < left - 8 or x + label_width / 2 > width:
                continue
            snapshot.append_color(theme.with_alpha(foreground, 0.05), rect(round(x), top, 1, plot_height))
            draw_layout(snapshot, label, x - label_width / 2, top + plot_height + 6, muted)

        visible = self.visible_slice(start, end)
        if not visible:
            return
        line_path, area_path, to_screen = self.build_paths(visible, start, end, low, high, left, top, plot_width, plot_height)
        snapshot.push_clip(rect(left, top - 2, plot_width * self.reveal + 1, plot_height + 4))
        snapshot.push_fill(area_path, Gsk.FillRule.WINDING)
        snapshot.append_linear_gradient(
            rect(left, top, plot_width, plot_height), point(0, top), point(0, top + plot_height),
            [color_stop(0.0, theme.with_alpha(series, 0.32)), color_stop(1.0, theme.with_alpha(series, 0.02))],
        )
        snapshot.pop()
        snapshot.append_stroke(line_path, stroke(2.0), series)
        snapshot.pop()

        if self.live_window and self.reveal >= 1.0:
            last_x, last_y = to_screen(*visible[-1])
            if left <= last_x <= left + plot_width + 1:
                snapshot.append_fill(circle_path(last_x, last_y, 6), Gsk.FillRule.WINDING, theme.with_alpha(series, 0.25))
                snapshot.append_fill(circle_path(last_x, last_y, 3.5), Gsk.FillRule.WINDING, series)

        if self.hover and left <= self.hover[0] <= left + plot_width:
            self.draw_hover(snapshot, visible, start, end, to_screen, left, top, plot_width, plot_height, foreground, series)

    def draw_hover(self, snapshot, visible, start, end, to_screen, left, top, plot_width, plot_height, foreground, series):
        hover_time = start + (self.hover[0] - left) / plot_width * (end - start)
        times = [timestamp for timestamp, _ in visible]
        index = bisect.bisect_left(times, hover_time)
        candidates = [position for position in (index - 1, index) if 0 <= position < len(visible)]
        nearest = visible[min(candidates, key=lambda position: abs(times[position] - hover_time))]
        x, y = to_screen(*nearest)
        if not (left - 1 <= x <= left + plot_width + 1):
            return
        snapshot.append_color(theme.with_alpha(foreground, 0.3), rect(round(x), top, 1, plot_height))
        snapshot.append_fill(circle_path(x, y, 7), Gsk.FillRule.WINDING, theme.surface_color())
        snapshot.append_fill(circle_path(x, y, 5), Gsk.FillRule.WINDING, series)

        value_layout = text_layout(self, self.format_value(nearest[1], max(self.digits, 1)), 10, Pango.Weight.BOLD)
        time_layout = text_layout(self, formatting.full_timestamp(nearest[0]), 8.5)
        value_width, value_height = value_layout.get_pixel_size()
        time_width, time_height = time_layout.get_pixel_size()
        box_width = max(value_width, time_width) + 20
        box_height = value_height + time_height + 14
        box_x = x + 12 if x + 12 + box_width <= left + plot_width + RIGHT_MARGIN else x - 12 - box_width
        box_y = max(2, min(y - box_height - 10, self.get_height() - box_height - 2))
        if box_y < 2:
            box_y = y + 12
        rounded = Gsk.RoundedRect()
        rounded.init_from_rect(rect(box_x, box_y, box_width, box_height), 8)
        snapshot.append_outset_shadow(rounded, theme.rgba("#000000", 0.18), 0, 2, 0, 8)
        snapshot.append_fill(rounded_rect_path(box_x, box_y, box_width, box_height, 8), Gsk.FillRule.WINDING, theme.surface_color())
        snapshot.append_stroke(rounded_rect_path(box_x, box_y, box_width, box_height, 8), stroke(1, False), theme.with_alpha(foreground, 0.12))
        snapshot.append_fill(circle_path(box_x + 12, box_y + 7 + value_height / 2, 4), Gsk.FillRule.WINDING, series)
        draw_layout(snapshot, value_layout, box_x + 20, box_y + 7, foreground)
        draw_layout(snapshot, time_layout, box_x + 10, box_y + 7 + value_height + 1, theme.with_alpha(foreground, 0.6))
