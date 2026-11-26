import sys
from pathlib import Path

from gi.repository import GLib

from linux_battery import MONITOR_ID

ENTRY_NAME = f"{MONITOR_ID}.desktop"
SYSTEM_ENTRY = Path("/etc/xdg/autostart") / ENTRY_NAME
USER_ENTRY = Path(GLib.get_user_config_dir()) / "autostart" / ENTRY_NAME
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def monitor_command():
    if Path("/usr/bin/linux-battery").exists():
        return ["/usr/bin/linux-battery", "--background"]
    return [sys.executable, "-m", "linux_battery", "--background"]


def entry_text(hidden):
    command = monitor_command()
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=Linux-Battery Monitor",
        "Comment=Records battery history and sends battery alerts",
        f"Exec={' '.join(command)}",
        "Icon=io.github.linuxbattery.LinuxBattery",
        "NoDisplay=true",
        "X-GNOME-Autostart-Delay=10",
        f"X-GNOME-Autostart-enabled={'false' if hidden else 'true'}",
    ]
    if not Path("/usr/bin/linux-battery").exists():
        lines.insert(5, f"Path={PROJECT_ROOT}")
    if hidden:
        lines.append("Hidden=true")
    return "\n".join(lines) + "\n"


def is_enabled():
    if USER_ENTRY.exists():
        text = USER_ENTRY.read_text()
        return "Hidden=true" not in text and "X-GNOME-Autostart-enabled=false" not in text
    return SYSTEM_ENTRY.exists()


def set_enabled(enabled):
    if enabled and SYSTEM_ENTRY.exists():
        USER_ENTRY.unlink(missing_ok=True)
        return
    USER_ENTRY.parent.mkdir(parents=True, exist_ok=True)
    USER_ENTRY.write_text(entry_text(hidden=not enabled))
