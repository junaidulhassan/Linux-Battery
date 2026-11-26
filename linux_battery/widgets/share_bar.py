from gi.repository import Adw, Gsk, Gtk

from linux_battery.widgets import theme
from linux_battery.widgets.drawing import rounded_rect_path

GAP = 3


class ShareBar(Gtk.Widget):
    __gtype_name__ = "LinuxBatteryShareBar"

    def __init__(self, first_color="orange", second_color="blue", height=12):
        super().__init__()
        self.first_color = first_color
        self.second_color = second_color
        self.fraction = None
        self.origin = 0.0
        self.target = 0.0
        self.set_size_request(-1, height)
        self.set_hexpand(True)
        self.animation = Adw.TimedAnimation.new(self, 0.0, 1.0, 700, Adw.CallbackAnimationTarget.new(self.on_frame))
        self.animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.queue_draw())

    def set_fraction(self, fraction):
        fraction = max(0.0, min(1.0, fraction))
        if self.fraction is None:
            self.origin = 0.0
        elif abs(fraction - self.target) < 0.001:
            return
        else:
            self.origin = self.fraction
        self.target = fraction
        self.animation.reset()
        self.animation.play()

    def on_frame(self, progress):
        self.fraction = self.origin + (self.target - self.origin) * progress
        self.queue_draw()

    def do_snapshot(self, snapshot):
        width, height = self.get_width(), self.get_height()
        radius = height / 2
        fraction = self.fraction or 0.0
        if self.fraction is None:
            snapshot.append_fill(rounded_rect_path(0, 0, width, height, radius), Gsk.FillRule.WINDING,
                                 theme.with_alpha(self.get_color(), 0.08))
            return
        first_width = (width - GAP) * fraction
        second_width = width - GAP - first_width
        if fraction >= 0.999:
            first_width, second_width = width, 0
        elif fraction <= 0.001:
            first_width, second_width = 0, width
        if first_width > 0.5:
            snapshot.append_fill(rounded_rect_path(0, 0, first_width, height, min(radius, first_width / 2)),
                                 Gsk.FillRule.WINDING, theme.series_color(self.first_color))
        if second_width > 0.5:
            snapshot.append_fill(rounded_rect_path(width - second_width, 0, second_width, height, min(radius, second_width / 2)),
                                 Gsk.FillRule.WINDING, theme.series_color(self.second_color))
