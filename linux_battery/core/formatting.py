import time

DASH = "—"


def number(value, digits=1, unit=""):
    if value is None:
        return DASH
    text = f"{value:,.{digits}f}"
    return f"{text} {unit}".strip() if unit else text


def duration_hours(hours):
    if hours is None or hours < 0:
        return DASH
    return duration_seconds(hours * 3600)


def duration_seconds(seconds):
    if seconds is None:
        return DASH
    seconds = int(seconds)
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min"


def relative_time(timestamp):
    delta = time.time() - timestamp
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)} min ago"
    if delta < 86400:
        return f"{int(delta // 3600)} h ago"
    return time.strftime("%b %d, %H:%M", time.localtime(timestamp))


def clock(timestamp, span_seconds=0):
    pattern = "%H:%M" if span_seconds <= 86400 * 1.5 else "%b %d"
    return time.strftime(pattern, time.localtime(timestamp))


def full_timestamp(timestamp):
    return time.strftime("%a %b %d, %H:%M:%S", time.localtime(timestamp))


def text_or_dash(value):
    return value if value not in (None, "") else DASH
