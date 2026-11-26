import threading

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from linux_battery.core import formatting
from linux_battery.core.history import DATABASE_FILE
from linux_battery.core.power_supply import read_all_attributes
from linux_battery.core.system_metrics import static_system_details
from linux_battery.pages.base import Page

UPOWER_STATES = {0: "Unknown", 1: "Charging", 2: "Discharging", 3: "Empty", 4: "Fully charged", 5: "Pending charge", 6: "Pending discharge"}
UPOWER_TECHNOLOGIES = {0: "Unknown", 1: "Lithium ion", 2: "Lithium polymer", 3: "Lithium iron phosphate", 4: "Lead acid", 5: "Nickel cadmium", 6: "Nickel metal hydride"}
UPOWER_HIDDEN = {"IconName", "Type", "PowerSupply", "HasHistory", "HasStatistics", "IsPresent", "IsRechargeable", "Online"}


def describe_upower(key, value):
    if key == "State":
        return UPOWER_STATES.get(value, str(value))
    if key == "Technology":
        return UPOWER_TECHNOLOGIES.get(value, str(value))
    if key == "UpdateTime":
        return formatting.full_timestamp(value) if value else formatting.DASH
    if key in ("TimeToEmpty", "TimeToFull"):
        return formatting.duration_seconds(value) if value else formatting.DASH
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value)


class AdvancedPage(Page):
    __gtype_name__ = "LinuxBatteryAdvancedPage"

    def __init__(self, hub, toast):
        super().__init__(hub, toast)
        self.preferences = Adw.PreferencesPage()
        self.preferences.set_vexpand(True)
        self.append(self.preferences)
        self.groups = []
        self.report_text = ""
        self.loading = False

        actions = Adw.PreferencesGroup(title="Raw Data", description="Values read directly from sysfs, UPower and the kernel")
        buttons = Gtk.Box(spacing=6)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Reload")
        refresh.add_css_class("flat")
        refresh.connect("clicked", lambda *_: self.load())
        copy = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text="Copy everything as text")
        copy.add_css_class("flat")
        copy.connect("clicked", self.on_copy)
        buttons.append(refresh)
        buttons.append(copy)
        actions.set_header_suffix(buttons)
        self.preferences.add(actions)
        self.entrance_targets = [self.preferences]

    def on_map(self, widget):
        super().on_map(widget)
        self.load()

    def refresh(self):
        pass

    def load(self):
        if self.loading or not self.hub.snapshot:
            return
        self.loading = True
        threading.Thread(target=self.collect, daemon=True).start()

    def collect(self):
        snapshot = self.hub.snapshot
        sections = []
        for supply in snapshot.batteries + snapshot.adapters:
            title = supply.name if not hasattr(supply, "display_name") else f"{supply.display_name} ({supply.name})"
            sections.append((title, supply.path, read_all_attributes(supply.path)))
        upower = self.hub.upower
        battery_properties = upower.device_properties(self.hub.battery_object_path) if self.hub.battery_object_path else {}
        daemon = upower.daemon_properties()
        system = static_system_details()
        rapl = self.hub.system.rapl
        store = self.hub.store
        first = store.first_timestamp()
        counts = store.execute("SELECT (SELECT COUNT(*) FROM samples), (SELECT COUNT(*) FROM events), (SELECT COUNT(*) FROM capacity)")[0]
        try:
            database_size = DATABASE_FILE.stat().st_size
        except OSError:
            database_size = 0
        storage = {
            "Database": str(DATABASE_FILE),
            "Size": f"{database_size / 1024:.0f} KiB",
            "Samples": f"{counts[0]:,}",
            "Events": f"{counts[1]:,}",
            "Capacity records": f"{counts[2]:,}",
            "Recording since": formatting.full_timestamp(first) if first else formatting.DASH,
            "Recorder": "This window" if self.hub.recorder.active else "Background monitor",
        }
        GLib.idle_add(self.apply, sections, battery_properties, daemon, system, rapl, storage)

    def apply(self, sections, battery_properties, daemon, system, rapl, storage):
        self.loading = False
        for group in self.groups:
            self.preferences.remove(group)
        self.groups = []
        report = []

        supplies = Adw.PreferencesGroup(title="Power Supplies", description="/sys/class/power_supply")
        for title, path, attributes in sections:
            expander = Adw.ExpanderRow(title=title, subtitle=path)
            expander.add_prefix(Gtk.Image.new_from_icon_name("battery-level-80-symbolic" if "BAT" in title else "ac-adapter-symbolic"))
            report.append(f"[{title}] {path}")
            for key, value in attributes.items():
                expander.add_row(self.property_row(key, value))
                report.append(f"  {key} = {value}")
            supplies.add(expander)
        self.add_group(supplies)

        if battery_properties:
            group = Adw.PreferencesGroup(title="UPower Battery Device", description=self.hub.battery_object_path)
            expander = Adw.ExpanderRow(title="Device properties", subtitle=f"{len(battery_properties)} values")
            report.append("[UPower battery]")
            for key in sorted(battery_properties):
                if key in UPOWER_HIDDEN:
                    continue
                value = describe_upower(key, battery_properties[key])
                expander.add_row(self.property_row(key, value))
                report.append(f"  {key} = {value}")
            group.add(expander)
            self.add_group(group)

        group = Adw.PreferencesGroup(title="System")
        report.append("[System]")
        uptime = system.pop("Uptime seconds", None)
        system["Uptime"] = formatting.duration_seconds(uptime) if uptime else None
        system["UPower version"] = daemon.get("DaemonVersion")
        system["On battery (UPower)"] = "Yes" if daemon.get("OnBattery") else "No"
        if daemon.get("LidIsPresent"):
            system["Lid"] = "Closed" if daemon.get("LidIsClosed") else "Open"
        for key, value in system.items():
            if value:
                group.add(self.property_row(key, value))
                report.append(f"  {key} = {value}")
        self.add_group(group)

        group = Adw.PreferencesGroup(title="CPU Energy Counters", description="Intel RAPL via /sys/class/powercap")
        if rapl.available:
            for name, path, _ in rapl.domains:
                group.add(self.property_row(name, str(path)))
        else:
            message = ("The kernel lets only root read these counters, to block power side-channel attacks."
                       if rapl.restricted else "No RAPL interface found on this system.")
            row = Adw.ActionRow(title="Unavailable", subtitle=message)
            row.set_subtitle_lines(0)
            group.add(row)
        self.add_group(group)

        group = Adw.PreferencesGroup(title="History Storage")
        open_folder = Gtk.Button(icon_name="folder-open-symbolic", tooltip_text="Open data folder", valign=Gtk.Align.CENTER)
        open_folder.add_css_class("flat")
        open_folder.connect("clicked", self.on_open_folder)
        group.set_header_suffix(open_folder)
        for key, value in storage.items():
            group.add(self.property_row(key, value))
        self.add_group(group)
        self.report_text = "\n".join(report)
        return GLib.SOURCE_REMOVE

    def add_group(self, group):
        self.preferences.add(group)
        self.groups.append(group)

    def property_row(self, key, value):
        row = Adw.ActionRow(title=key, subtitle=str(value))
        row.add_css_class("property")
        row.set_subtitle_selectable(True)
        return row

    def on_copy(self, button):
        if not self.report_text:
            return
        Gdk.Display.get_default().get_clipboard().set(self.report_text)
        self.toast("Copied raw data to the clipboard")

    def on_open_folder(self, button):
        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(str(DATABASE_FILE.parent)))
        launcher.launch(self.get_root(), None, None)
