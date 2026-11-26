import json
import os
from pathlib import Path

from gi.repository import GLib

CONFIG_DIR = Path(GLib.get_user_config_dir()) / "linux-battery"
DATA_DIR = Path(GLib.get_user_data_dir()) / "linux-battery"
SETTINGS_FILE = CONFIG_DIR / "settings.json"

DEFAULTS = {
    "refresh_interval": 2,
    "sample_interval": 30,
    "retention_days": 180,
    "notifications": True,
    "notify_charger": False,
    "notify_drain": True,
    "notify_charge_limit": True,
    "low_level": 20,
    "critical_level": 10,
    "high_temperature": 45,
    "window_width": 1180,
    "window_height": 820,
}


class Settings:
    def __init__(self, path=SETTINGS_FILE):
        self.path = path
        self.values = dict(DEFAULTS)
        self.loaded_mtime = None
        self.load()

    def load(self):
        try:
            stored = json.loads(self.path.read_text())
            self.loaded_mtime = self.path.stat().st_mtime
        except (OSError, ValueError):
            return
        if isinstance(stored, dict):
            self.values.update({key: value for key, value in stored.items() if key in DEFAULTS})

    def reload_if_changed(self):
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return
        if mtime != self.loaded_mtime:
            self.load()

    def get(self, key):
        return self.values.get(key, DEFAULTS.get(key))

    def set(self, key, value):
        if self.values.get(key) == value:
            return
        self.values[key] = value
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.values, indent=2))
        os.replace(temporary, self.path)
        self.loaded_mtime = self.path.stat().st_mtime
