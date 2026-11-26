import os

from gi.repository import Adw, Gio, GLib, Gtk

from linux_battery import MONITOR_ID
from linux_battery.core import autostart

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def monitor_running():
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                               GLib.Variant("(s)", (MONITOR_ID,)), GLib.VariantType.new("(b)"), Gio.DBusCallFlags.NONE, 1000, None)
        return result.unpack()[0]
    except GLib.Error:
        return False


def start_monitor():
    launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
    command = autostart.monitor_command()
    if command[0] != "/usr/bin/linux-battery":
        launcher.set_cwd(PROJECT_ROOT)
    launcher.spawnv(command)


class PreferencesDialog(Adw.PreferencesDialog):
    __gtype_name__ = "LinuxBatteryPreferencesDialog"

    def __init__(self, settings, hub):
        super().__init__(title="Preferences")
        self.settings = settings
        self.hub = hub
        page = Adw.PreferencesPage(title="General", icon_name="preferences-system-symbolic")
        self.add(page)

        monitoring = Adw.PreferencesGroup(title="Monitoring")
        monitoring.add(self.spin_row("refresh_interval", "Refresh interval", "Seconds between live updates", 1, 10, 1, self.on_refresh_changed))
        monitoring.add(self.spin_row("sample_interval", "History sample interval", "Seconds between saved samples", 15, 300, 15))
        monitoring.add(self.spin_row("retention_days", "Keep history for", "Days", 7, 730, 1))
        page.add(monitoring)

        background = Adw.PreferencesGroup(
            title="Background Monitor",
            description="A lightweight service keeps recording history and sends alerts while this window is closed.",
        )
        self.autostart_row = Adw.SwitchRow(title="Start automatically at login")
        self.autostart_row.set_active(autostart.is_enabled())
        self.autostart_row.connect("notify::active", self.on_autostart_changed)
        background.add(self.autostart_row)
        self.status_row = Adw.ActionRow(title="Status")
        self.start_button = Gtk.Button(label="Start now", valign=Gtk.Align.CENTER)
        self.start_button.connect("clicked", self.on_start_monitor)
        self.status_row.add_suffix(self.start_button)
        background.add(self.status_row)
        page.add(background)
        self.update_status()

        notifications = Adw.PreferencesGroup(title="Notifications")
        notifications.add(self.switch_row("notifications", "Enable notifications", None))
        notifications.add(self.spin_row("low_level", "Low battery warning", "Percent", 5, 50, 1))
        notifications.add(self.spin_row("critical_level", "Critical battery warning", "Percent", 3, 30, 1))
        notifications.add(self.spin_row("high_temperature", "High temperature warning", "°C, for batteries with a sensor", 35, 65, 1))
        notifications.add(self.switch_row("notify_charge_limit", "Charge limit reached", "Alert when charging stops at your limit"))
        notifications.add(self.switch_row("notify_drain", "Unusual drain", "Alert when power draw is well above your usual average"))
        notifications.add(self.switch_row("notify_charger", "Charger connected or disconnected", None))
        page.add(notifications)

    def spin_row(self, key, title, subtitle, low, high, step, callback=None):
        row = Adw.SpinRow.new_with_range(low, high, step)
        row.set_title(title)
        if subtitle:
            row.set_subtitle(subtitle)
        row.set_value(self.settings.get(key))

        def changed(widget, _):
            self.settings.set(key, int(widget.get_value()))
            if callback:
                callback()

        row.connect("notify::value", changed)
        return row

    def switch_row(self, key, title, subtitle):
        row = Adw.SwitchRow(title=title)
        if subtitle:
            row.set_subtitle(subtitle)
        row.set_active(bool(self.settings.get(key)))
        row.connect("notify::active", lambda widget, _: self.settings.set(key, widget.get_active()))
        return row

    def on_refresh_changed(self):
        self.hub.schedule()

    def on_autostart_changed(self, row, _):
        try:
            autostart.set_enabled(row.get_active())
        except OSError as error:
            self.add_toast(Adw.Toast.new(f"Couldn't update autostart: {error}"))

    def update_status(self):
        running = monitor_running()
        self.status_row.set_subtitle("Running" if running else "Not running")
        self.start_button.set_visible(not running)

    def on_start_monitor(self, button):
        try:
            start_monitor()
        except GLib.Error as error:
            self.add_toast(Adw.Toast.new(f"Couldn't start the monitor: {error.message}"))
            return
        GLib.timeout_add(1200, lambda: self.update_status() or GLib.SOURCE_REMOVE)
