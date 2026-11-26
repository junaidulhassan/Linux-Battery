from gi.repository import Adw, Gtk

from linux_battery.core.formatting import DASH


class AnimatedNumber(Gtk.Label):
    __gtype_name__ = "LinuxBatteryAnimatedNumber"

    def __init__(self, digits=1, unit="", duration=650, **properties):
        super().__init__(**properties)
        self.digits = digits
        self.unit = unit
        self.current = None
        self.start_value = 0.0
        self.target = None
        self.add_css_class("numeric")
        self.animation = Adw.TimedAnimation.new(self, 0.0, 1.0, duration, Adw.CallbackAnimationTarget.new(self.on_frame))
        self.animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        self.set_text(DASH)

    def format(self, value):
        text = f"{value:,.{self.digits}f}"
        return f"{text} {self.unit}" if self.unit else text

    def set_value(self, value):
        if value is None:
            self.animation.reset()
            self.current = None
            self.target = None
            self.set_text(DASH)
            return
        if self.target is not None and abs(value - self.target) < 10 ** -(self.digits + 1):
            return
        if self.current is None or not self.get_mapped():
            self.current = value
            self.target = value
            self.set_text(self.format(value))
            return
        self.start_value = self.current
        self.target = value
        self.animation.reset()
        self.animation.play()

    def on_frame(self, progress):
        if self.target is None:
            return
        self.current = self.start_value + (self.target - self.start_value) * progress
        self.set_text(self.format(self.current))
