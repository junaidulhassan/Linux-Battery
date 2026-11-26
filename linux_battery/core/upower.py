from gi.repository import Gio, GLib

UPOWER_NAME = "org.freedesktop.UPower"
UPOWER_PATH = "/org/freedesktop/UPower"
DEVICE_INTERFACE = "org.freedesktop.UPower.Device"
PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"
PROFILE_SERVICES = (
    ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
    ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
)
DEVICE_TYPE_BATTERY = 2
CALL_TIMEOUT_MS = 2000


def unpack(variant):
    return variant.unpack() if variant is not None else None


class UPowerClient:
    def __init__(self):
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            self.bus = None
        self.profile_service = None

    @property
    def available(self):
        return self.bus is not None

    def call(self, name, path, interface, method, parameters=None, reply_type=None):
        if not self.bus:
            return None
        try:
            result = self.bus.call_sync(
                name, path, interface, method, parameters,
                GLib.VariantType.new(reply_type) if reply_type else None,
                Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None,
            )
        except GLib.Error:
            return None
        return unpack(result)

    def daemon_properties(self):
        result = self.call(UPOWER_NAME, UPOWER_PATH, PROPERTIES_INTERFACE, "GetAll",
                           GLib.Variant("(s)", (UPOWER_NAME,)), "(a{sv})")
        return result[0] if result else {}

    def device_paths(self):
        result = self.call(UPOWER_NAME, UPOWER_PATH, UPOWER_NAME, "EnumerateDevices", None, "(ao)")
        return list(result[0]) if result else []

    def device_properties(self, path):
        result = self.call(UPOWER_NAME, path, PROPERTIES_INTERFACE, "GetAll",
                           GLib.Variant("(s)", (DEVICE_INTERFACE,)), "(a{sv})")
        return result[0] if result else {}

    def battery_path(self, native_name=None):
        for path in self.device_paths():
            properties = self.device_properties(path)
            if properties.get("Type") != DEVICE_TYPE_BATTERY or not properties.get("PowerSupply"):
                continue
            if native_name is None or properties.get("NativePath") == native_name:
                return path
        return None

    def history(self, path, kind, seconds, resolution=600):
        result = self.call(UPOWER_NAME, path, DEVICE_INTERFACE, "GetHistory",
                           GLib.Variant("(suu)", (kind, seconds, resolution)), "(a(udu))")
        return sorted(result[0]) if result else []

    def statistics(self, path, kind):
        result = self.call(UPOWER_NAME, path, DEVICE_INTERFACE, "GetStatistics",
                           GLib.Variant("(s)", (kind,)), "(a(dd))")
        return list(result[0]) if result else []

    def enable_charge_threshold(self, path, enabled, callback):
        if not self.bus:
            callback(False, "System bus unavailable")
            return

        def finished(connection, task):
            try:
                connection.call_finish(task)
                callback(True, None)
            except GLib.Error as error:
                callback(False, error.message)

        self.bus.call(
            UPOWER_NAME, path, DEVICE_INTERFACE, "EnableChargeThreshold",
            GLib.Variant("(b)", (enabled,)), None,
            Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 60000, None, finished,
        )

    def subscribe(self, callback):
        if not self.bus:
            return None

        def on_signal(connection, sender, path, interface, signal, parameters):
            callback(path)

        return self.bus.signal_subscribe(
            UPOWER_NAME, PROPERTIES_INTERFACE, "PropertiesChanged", None, None,
            Gio.DBusSignalFlags.NONE, on_signal,
        )

    def resolve_profile_service(self):
        if self.profile_service is None:
            for name, path in PROFILE_SERVICES:
                interface = name
                result = self.call(name, path, PROPERTIES_INTERFACE, "Get",
                                   GLib.Variant("(ss)", (interface, "ActiveProfile")), "(v)")
                if result is not None:
                    self.profile_service = (name, path)
                    break
            else:
                self.profile_service = ()
        return self.profile_service or None

    def power_profiles(self):
        service = self.resolve_profile_service()
        if not service:
            return None, []
        name, path = service
        result = self.call(name, path, PROPERTIES_INTERFACE, "GetAll", GLib.Variant("(s)", (name,)), "(a{sv})")
        if not result:
            return None, []
        properties = result[0]
        profiles = [profile.get("Profile") for profile in properties.get("Profiles", []) if profile.get("Profile")]
        return properties.get("ActiveProfile"), profiles

    def set_power_profile(self, profile, callback):
        service = self.resolve_profile_service()
        if not service:
            callback(False, "Power profiles daemon is not running")
            return
        name, path = service

        def finished(connection, task):
            try:
                connection.call_finish(task)
                callback(True, None)
            except GLib.Error as error:
                callback(False, error.message)

        self.bus.call(
            name, path, PROPERTIES_INTERFACE, "Set",
            GLib.Variant("(ssv)", (name, "ActiveProfile", GLib.Variant("s", profile))), None,
            Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 30000, None, finished,
        )
