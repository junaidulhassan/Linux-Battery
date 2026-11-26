import os
import threading
from pathlib import Path

from gi.repository import Adw, GLib, Gtk

from linux_battery.core import charge_control, formatting
from linux_battery.core.power_supply import read_text
from linux_battery.pages.base import Page
from linux_battery.widgets.components import InfoRow, LevelRow

PRESETS = (("Max lifespan", 50, 60), ("Balanced", 75, 80), ("Full capacity", 95, 100))


class BatteryPage(Page):
    __gtype_name__ = "LinuxBatteryBatteryPage"

    def __init__(self, hub, toast):
        super().__init__(hub, toast)
        self.selected_index = 0
        self.upower_properties = {}
        self.syncing = False
        self.driver_cache = {}
        self.preferences = Adw.PreferencesPage()
        self.preferences.set_vexpand(True)
        self.append(self.preferences)

        self.selector_group = Adw.PreferencesGroup()
        self.selector = Adw.ComboRow(title="Battery")
        self.selector.connect("notify::selected", self.on_battery_selected)
        self.selector_group.add(self.selector)
        self.selector_group.set_visible(False)
        self.preferences.add(self.selector_group)
        self.known_batteries = ()

        identity = Adw.PreferencesGroup(title="Identity", description="As reported by the battery firmware")
        self.rows = {}
        for key, title in (("manufacturer", "Manufacturer"), ("model", "Model"), ("serial", "Serial number"),
                           ("technology", "Chemistry"), ("name", "Kernel name"), ("driver", "Driver")):
            self.rows[key] = InfoRow(title)
            identity.add(self.rows[key])
        self.preferences.add(identity)

        capacity = Adw.PreferencesGroup(title="Capacity &amp; Health")
        self.health_row = LevelRow("Health", "Full-charge capacity as a share of design capacity", 65, 80)
        capacity.add(self.health_row)
        self.charge_row = LevelRow("Current charge")
        capacity.add(self.charge_row)
        for key, title, subtitle in (
            ("design", "Design capacity", "When new"),
            ("full", "Full-charge capacity", "Now"),
            ("lost", "Capacity lost", "Wear since manufacture"),
            ("energy", "Stored energy", None),
            ("charge_design", "Design charge", None),
            ("charge_full", "Full charge", None),
            ("cycles", "Cycle count", None),
            ("level", "Capacity level", "Firmware classification"),
        ):
            self.rows[key] = InfoRow(title, subtitle)
            capacity.add(self.rows[key])
        self.preferences.add(capacity)

        electrical = Adw.PreferencesGroup(title="Electrical")
        for key, title, subtitle in (
            ("status", "Status", None),
            ("voltage", "Voltage", None),
            ("voltage_design", "Design voltage", "Minimum design voltage"),
            ("current", "Current", None),
            ("power", "Power", None),
            ("temperature", "Temperature", None),
            ("time", "Time estimate", None),
        ):
            self.rows[key] = InfoRow(title, subtitle)
            electrical.add(self.rows[key])
        self.preferences.add(electrical)

        self.control_group = Adw.PreferencesGroup(
            title="Charge Control",
            description="Keeping a lithium battery below 100% when you're mostly plugged in can greatly extend its lifespan.",
        )
        self.threshold_switch = Adw.SwitchRow(title="Use charge limit", subtitle="Managed by UPower")
        self.threshold_switch.connect("notify::active", self.on_threshold_switch)
        self.control_group.add(self.threshold_switch)
        self.start_row = Adw.SpinRow.new_with_range(0, 99, 1)
        self.start_row.set_title("Start charging below")
        self.start_row.set_subtitle("Percent")
        self.end_row = Adw.SpinRow.new_with_range(1, 100, 1)
        self.end_row.set_title("Stop charging at")
        self.end_row.set_subtitle("Percent")
        self.control_group.add(self.start_row)
        self.control_group.add(self.end_row)
        preset_row = Adw.ActionRow(title="Presets")
        presets = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        for title, start, end in PRESETS:
            button = Gtk.Button(label=title)
            button.add_css_class("pill")
            button.add_css_class("flat")
            button.set_tooltip_text(f"{start}% to {end}%")
            button.connect("clicked", self.on_preset, start, end)
            presets.append(button)
        preset_row.add_suffix(presets)
        self.control_group.add(preset_row)
        apply_row = Adw.ActionRow(title="Apply thresholds", subtitle="Requires administrator authorization")
        self.apply_button = Gtk.Button(label="Apply", valign=Gtk.Align.CENTER)
        self.apply_button.add_css_class("suggested-action")
        self.apply_button.connect("clicked", self.on_apply_thresholds)
        apply_row.add_suffix(self.apply_button)
        self.control_group.add(apply_row)
        self.mode_row = Adw.ComboRow(title="Charging mode", subtitle="Firmware charging algorithm")
        self.mode_row.connect("notify::selected", self.on_mode_selected)
        self.control_group.add(self.mode_row)
        self.preferences.add(self.control_group)
        self.thresholds_loaded = False
        self.modes_loaded = None

        self.entrance_targets = [self.preferences]

    def current_battery(self):
        batteries = self.hub.snapshot.batteries
        if not batteries:
            return None
        return batteries[min(self.selected_index, len(batteries) - 1)]

    def on_battery_selected(self, row, _):
        self.selected_index = row.get_selected()
        self.thresholds_loaded = False
        self.modes_loaded = None
        self.refresh()

    def on_map(self, widget):
        super().on_map(widget)
        threading.Thread(target=self.load_upower_properties, daemon=True).start()

    def load_upower_properties(self):
        path = self.hub.battery_object_path
        properties = self.hub.upower.device_properties(path) if path else {}
        GLib.idle_add(self.apply_upower_properties, properties)

    def apply_upower_properties(self, properties):
        self.upower_properties = properties
        supported = bool(properties.get("ChargeThresholdSupported"))
        self.threshold_switch.set_visible(supported)
        self.syncing = True
        self.threshold_switch.set_active(bool(properties.get("ChargeThresholdEnabled")))
        self.syncing = False
        return GLib.SOURCE_REMOVE

    def refresh(self):
        snapshot = self.hub.snapshot
        names = tuple(battery.name for battery in snapshot.batteries)
        if names != self.known_batteries:
            self.known_batteries = names
            self.selector.set_model(Gtk.StringList.new(list(names)))
            self.selector_group.set_visible(len(names) > 1)
        battery = self.current_battery()
        if not battery:
            return
        rows = self.rows
        rows["manufacturer"].set_value(battery.manufacturer)
        rows["model"].set_value(battery.model)
        rows["serial"].set_value(battery.serial)
        rows["technology"].set_value(battery.technology)
        rows["name"].set_value(battery.name)
        rows["driver"].set_value(self.driver_name(battery))

        health = battery.health_percent
        self.health_row.set_level(health, formatting.number(health, 1, "%"))
        self.charge_row.set_level(battery.percent, formatting.number(battery.percent, 0, "%"))
        rows["design"].set_value(formatting.number(battery.energy_full_design, 2, "Wh"))
        rows["full"].set_value(formatting.number(battery.energy_full, 2, "Wh"))
        lost = battery.capacity_lost
        rows["lost"].set_value(f"{formatting.number(lost, 2, 'Wh')} ({formatting.number(battery.wear_percent, 1, '%')})" if lost is not None else None)
        rows["energy"].set_value(formatting.number(battery.energy_now, 2, "Wh"))
        rows["charge_design"].set_value(formatting.number(battery.charge_full_design * 1000, 0, "mAh") if battery.charge_full_design else None)
        rows["charge_full"].set_value(formatting.number(battery.charge_full * 1000, 0, "mAh") if battery.charge_full else None)
        rows["cycles"].set_value(battery.cycle_count or "Not reported by firmware")
        rows["level"].set_value(battery.capacity_level)

        rows["status"].set_value(battery.status)
        rows["voltage"].set_value(formatting.number(battery.voltage, 3, "V"))
        rows["voltage_design"].set_value(formatting.number(battery.voltage_design, 2, "V"))
        rows["current"].set_value(formatting.number(battery.current, 3, "A"))
        rows["power"].set_value(formatting.number(battery.power, 2, "W"))
        rows["temperature"].set_value(formatting.number(battery.temperature, 1, "°C") if battery.temperature is not None else "No sensor")
        if battery.hours_to_empty:
            rows["time"].set_value(f"{formatting.duration_hours(battery.hours_to_empty)} to empty")
        elif battery.hours_to_full:
            rows["time"].set_value(f"{formatting.duration_hours(battery.hours_to_full)} to full")
        else:
            rows["time"].set_value(None)

        self.control_group.set_visible(battery.thresholds_supported or bool(battery.charge_modes))
        for row in (self.start_row, self.end_row, self.apply_button.get_parent()):
            row.set_sensitive(battery.thresholds_supported)
        if battery.thresholds_supported and not self.thresholds_loaded:
            self.thresholds_loaded = True
            self.start_row.set_value(battery.charge_start_threshold or 0)
            self.end_row.set_value(battery.charge_end_threshold or 100)
        if battery.charge_modes != self.modes_loaded:
            self.modes_loaded = list(battery.charge_modes)
            self.syncing = True
            self.mode_row.set_model(Gtk.StringList.new(battery.charge_modes))
            if battery.charge_mode in battery.charge_modes:
                self.mode_row.set_selected(battery.charge_modes.index(battery.charge_mode))
            self.syncing = False
        self.mode_row.set_visible(bool(battery.charge_modes))

    def driver_name(self, battery):
        if battery.name not in self.driver_cache:
            try:
                self.driver_cache[battery.name] = os.path.basename(os.readlink(f"{battery.path}/device/driver"))
            except OSError:
                modalias = read_text(Path(battery.path) / "device" / "modalias")
                self.driver_cache[battery.name] = f"ACPI battery ({modalias.rstrip(':')})" if modalias and modalias.startswith("acpi:PNP0C0A") else modalias
        return self.driver_cache[battery.name]

    def on_preset(self, button, start, end):
        self.start_row.set_value(start)
        self.end_row.set_value(end)

    def on_apply_thresholds(self, button):
        battery = self.current_battery()
        start, end = int(self.start_row.get_value()), int(self.end_row.get_value())
        if start >= end:
            self.toast("The start threshold must be lower than the stop threshold")
            return
        button.set_sensitive(False)

        def finished(success, message):
            button.set_sensitive(True)
            self.toast(f"Charge limit set to {start}–{end}%" if success else f"Couldn't set thresholds: {message}")
            self.hub.poll(force_sample=True)

        charge_control.apply_thresholds(battery.name, start, end, finished)

    def on_threshold_switch(self, row, _):
        if self.syncing:
            return
        enabled = row.get_active()
        path = self.hub.battery_object_path

        def finished(success, message):
            if not success:
                self.syncing = True
                row.set_active(not enabled)
                self.syncing = False
                self.toast(f"Couldn't change charge limit: {message}")
            else:
                self.toast("Charge limit enabled" if enabled else "Charge limit disabled")
            self.hub.poll(force_sample=True)

        self.hub.upower.enable_charge_threshold(path, enabled, finished)

    def on_mode_selected(self, row, _):
        if self.syncing or not self.modes_loaded:
            return
        battery = self.current_battery()
        mode = self.modes_loaded[row.get_selected()]
        if mode == battery.charge_mode:
            return

        def finished(success, message):
            self.toast(f"Charging mode set to {mode}" if success else f"Couldn't change mode: {message}")
            if not success:
                self.modes_loaded = None
            self.hub.poll(force_sample=True)

        charge_control.apply_charge_mode(battery.name, mode, finished)
