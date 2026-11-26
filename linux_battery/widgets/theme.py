from gi.repository import Adw, Gdk

SERIES_COLORS = {
    "blue": ("#1c71d8", "#62a0ea"),
    "orange": ("#e66100", "#ffa348"),
    "purple": ("#813d9c", "#c061cb"),
    "teal": ("#0e7c86", "#4fd1d9"),
    "red": ("#c01c28", "#ff7b63"),
    "green": ("#26a269", "#57e389"),
    "yellow": ("#c88800", "#f8e45c"),
}

STATUS_COLORS = {
    "success": ("#26a269", "#57e389"),
    "warning": ("#c88800", "#f6d32d"),
    "error": ("#c01c28", "#ff7b63"),
    "neutral": ("#77767b", "#9a9996"),
}


def rgba(hex_value, alpha=1.0):
    color = Gdk.RGBA()
    color.parse(hex_value)
    color.alpha = alpha
    return color


def is_dark():
    return Adw.StyleManager.get_default().get_dark()


def series_color(name, alpha=1.0):
    light, dark = SERIES_COLORS.get(name, SERIES_COLORS["blue"])
    return rgba(dark if is_dark() else light, alpha)


def status_color(tone, alpha=1.0):
    light, dark = STATUS_COLORS.get(tone, STATUS_COLORS["neutral"])
    return rgba(dark if is_dark() else light, alpha)


def accent_color(alpha=1.0):
    manager = Adw.StyleManager.get_default()
    if hasattr(manager, "get_accent_color_rgba"):
        color = manager.get_accent_color_rgba().copy()
        color.alpha = alpha
        return color
    return series_color("blue", alpha)


def with_alpha(color, alpha):
    copy = color.copy()
    copy.alpha = color.alpha * alpha
    return copy


def surface_color():
    return rgba("#2e2e32" if is_dark() else "#ffffff")


def level_tone(percent):
    if percent is None:
        return "neutral"
    if percent <= 15:
        return "error"
    if percent <= 30:
        return "warning"
    return "success"
