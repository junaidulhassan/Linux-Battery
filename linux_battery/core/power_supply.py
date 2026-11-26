import os
import time
from dataclasses import dataclass, field
from pathlib import Path

SYSFS_ROOT = Path("/sys/class/power_supply")
MICRO = 1_000_000
ADAPTER_TYPES = {"Mains", "USB", "USB_C", "USB_PD", "USB_PD_DRP", "Wireless", "USB_DCP", "USB_CDP", "USB_ACA"}
SKIPPED_ATTRIBUTES = {"uevent"}


def read_text(path):
    try:
        return path.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return None


def parse_uevent(directory):
    values = {}
    text = read_text(directory / "uevent")
    if not text:
        return values
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key.startswith("POWER_SUPPLY_"):
            values[key[len("POWER_SUPPLY_"):].lower()] = value
    return values


def scaled(values, key, divisor=MICRO):
    raw = values.get(key)
    if raw is None or raw == "":
        return None
    try:
        return int(raw) / divisor
    except ValueError:
        return None


def integer(values, key):
    raw = values.get(key)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def parse_choice_list(text):
    options = []
    active = None
    for token in (text or "").split():
        if token.startswith("[") and token.endswith("]"):
            token = token[1:-1]
            active = token
        options.append(token)
    return options, active


def read_integer_file(path):
    text = read_text(path)
    if text is None:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def driver_details(directory):
    device = directory / "device"
    details = {}
    try:
        details["driver"] = os.path.basename(os.readlink(device / "driver"))
    except OSError:
        pass
    modalias = read_text(device / "modalias")
    if modalias:
        details["modalias"] = modalias
    try:
        details["device_path"] = str(device.resolve())
    except OSError:
        pass
    return details


@dataclass
class BatteryReading:
    name: str
    path: str
    present: bool = True
    status: str = "Unknown"
    technology: str = None
    manufacturer: str = None
    model: str = None
    serial: str = None
    capacity_level: str = None
    percent: float = None
    cycle_count: int = None
    voltage: float = None
    voltage_design: float = None
    current: float = None
    power: float = None
    energy_now: float = None
    energy_full: float = None
    energy_full_design: float = None
    charge_now: float = None
    charge_full: float = None
    charge_full_design: float = None
    temperature: float = None
    charge_start_threshold: int = None
    charge_end_threshold: int = None
    charge_modes: list = field(default_factory=list)
    charge_mode: str = None
    raw: dict = field(default_factory=dict)

    @property
    def health_percent(self):
        if self.energy_full and self.energy_full_design:
            return min(self.energy_full / self.energy_full_design * 100, 100.0)
        return None

    @property
    def wear_percent(self):
        health = self.health_percent
        return None if health is None else max(0.0, 100.0 - health)

    @property
    def capacity_lost(self):
        if self.energy_full and self.energy_full_design:
            return max(0.0, self.energy_full_design - self.energy_full)
        return None

    @property
    def is_charging(self):
        return self.status == "Charging"

    @property
    def is_discharging(self):
        return self.status == "Discharging"

    @property
    def thresholds_supported(self):
        return self.charge_end_threshold is not None

    @property
    def hours_to_empty(self):
        if self.is_discharging and self.power and self.power > 0.05 and self.energy_now:
            return self.energy_now / self.power
        return None

    @property
    def hours_to_full(self):
        if not (self.is_charging and self.power and self.power > 0.05 and self.energy_full and self.energy_now is not None):
            return None
        limit = (self.charge_end_threshold or 100) / 100
        remaining = max(self.energy_full * limit - self.energy_now, 0.0)
        return remaining / self.power


@dataclass
class AdapterReading:
    name: str
    path: str
    kind: str = None
    online: bool = False
    usb_types: list = field(default_factory=list)
    usb_type: str = None
    voltage: float = None
    voltage_max: float = None
    voltage_min: float = None
    current: float = None
    current_max: float = None
    charge_type: str = None
    raw: dict = field(default_factory=dict)

    @property
    def display_name(self):
        if self.kind == "Mains":
            return "AC Adapter"
        if "USBC" in self.name or self.kind in ("USB", "USB_C", "USB_PD"):
            digits = "".join(character for character in self.name.rsplit(":", 1)[-1] if character.isdigit())
            return f"USB-C Port {int(digits)}" if digits else "USB-C Port"
        return self.name

    @property
    def max_power(self):
        if self.voltage_max and self.current_max:
            return self.voltage_max * self.current_max
        return None

    @property
    def input_power(self):
        if self.online and self.voltage and self.current:
            return self.voltage * self.current
        return None


@dataclass
class PowerSnapshot:
    timestamp: float
    batteries: list
    adapters: list

    @property
    def battery(self):
        if not self.batteries:
            return None
        if len(self.batteries) == 1:
            return self.batteries[0]
        return combine_batteries(self.batteries)

    @property
    def ac_online(self):
        return any(adapter.online for adapter in self.adapters)

    @property
    def active_adapters(self):
        return [adapter for adapter in self.adapters if adapter.online]


def combine_batteries(batteries):
    first = batteries[0]

    def total(attribute):
        values = [getattr(battery, attribute) for battery in batteries if getattr(battery, attribute) is not None]
        return sum(values) if values else None

    statuses = {battery.status for battery in batteries}
    status = "Charging" if "Charging" in statuses else "Discharging" if "Discharging" in statuses else first.status
    combined = BatteryReading(
        name="+".join(battery.name for battery in batteries),
        path=first.path,
        status=status,
        technology=first.technology,
        manufacturer=first.manufacturer,
        model=f"{len(batteries)} batteries",
        energy_now=total("energy_now"),
        energy_full=total("energy_full"),
        energy_full_design=total("energy_full_design"),
        power=total("power"),
        voltage=first.voltage,
        current=total("current"),
        temperature=max((battery.temperature for battery in batteries if battery.temperature is not None), default=None),
        charge_start_threshold=first.charge_start_threshold,
        charge_end_threshold=first.charge_end_threshold,
    )
    if combined.energy_now and combined.energy_full:
        combined.percent = round(combined.energy_now / combined.energy_full * 100, 1)
    return combined


def read_battery(directory):
    values = parse_uevent(directory)
    voltage = scaled(values, "voltage_now")
    voltage_design = scaled(values, "voltage_min_design") or scaled(values, "voltage_max_design")
    reference_voltage = voltage_design or voltage
    charge_now = scaled(values, "charge_now")
    charge_full = scaled(values, "charge_full")
    charge_full_design = scaled(values, "charge_full_design")

    def energy(energy_key, charge_value):
        value = scaled(values, energy_key)
        if value is None and charge_value is not None and reference_voltage:
            value = charge_value * reference_voltage
        return value

    current = scaled(values, "current_now")
    current = abs(current) if current is not None else None
    power = scaled(values, "power_now")
    power = abs(power) if power is not None else None
    if power is None and current is not None and voltage:
        power = current * voltage
    if current is None and power is not None and voltage:
        current = power / voltage

    energy_now = energy("energy_now", charge_now)
    energy_full = energy("energy_full", charge_full)
    percent = integer(values, "capacity")
    if percent is None and energy_now and energy_full:
        percent = round(energy_now / energy_full * 100)

    temperature = scaled(values, "temp", 10)
    cycle_count = integer(values, "cycle_count")
    modes_text = read_text(directory / "charge_types") or values.get("charge_type")
    charge_modes, charge_mode = parse_choice_list(modes_text)
    if charge_mode is None and len(charge_modes) == 1:
        charge_mode = charge_modes[0]
        charge_modes = []

    return BatteryReading(
        name=directory.name,
        path=str(directory),
        present=values.get("present", "1") == "1",
        status=values.get("status", "Unknown"),
        technology=values.get("technology"),
        manufacturer=values.get("manufacturer"),
        model=values.get("model_name"),
        serial=values.get("serial_number"),
        capacity_level=values.get("capacity_level"),
        percent=percent,
        cycle_count=cycle_count if cycle_count else None,
        voltage=voltage,
        voltage_design=voltage_design,
        current=current,
        power=power,
        energy_now=energy_now,
        energy_full=energy_full,
        energy_full_design=energy("energy_full_design", charge_full_design),
        charge_now=charge_now,
        charge_full=charge_full,
        charge_full_design=charge_full_design,
        temperature=temperature,
        charge_start_threshold=read_integer_file(directory / "charge_control_start_threshold"),
        charge_end_threshold=read_integer_file(directory / "charge_control_end_threshold"),
        charge_modes=charge_modes,
        charge_mode=charge_mode,
        raw=values,
    )


def read_adapter(directory):
    values = parse_uevent(directory)
    usb_types, usb_type = parse_choice_list(values.get("usb_type"))
    return AdapterReading(
        name=directory.name,
        path=str(directory),
        kind=values.get("type"),
        online=values.get("online") == "1",
        usb_types=usb_types,
        usb_type=usb_type,
        voltage=scaled(values, "voltage_now"),
        voltage_max=scaled(values, "voltage_max"),
        voltage_min=scaled(values, "voltage_min"),
        current=scaled(values, "current_now"),
        current_max=scaled(values, "current_max"),
        charge_type=values.get("charge_type"),
        raw=values,
    )


def scan_power_supplies(root=SYSFS_ROOT):
    batteries = []
    adapters = []
    try:
        directories = sorted(root.iterdir())
    except OSError:
        directories = []
    for directory in directories:
        kind = read_text(directory / "type")
        if kind == "Battery":
            if read_text(directory / "scope") == "Device":
                continue
            batteries.append(read_battery(directory))
        elif kind in ADAPTER_TYPES:
            adapters.append(read_adapter(directory))
    return PowerSnapshot(timestamp=time.time(), batteries=batteries, adapters=adapters)


def read_all_attributes(path):
    directory = Path(path)
    attributes = {}
    try:
        entries = sorted(os.scandir(directory), key=lambda entry: entry.name)
    except OSError:
        return attributes
    for entry in entries:
        if entry.name in SKIPPED_ATTRIBUTES or not entry.is_file(follow_symlinks=False):
            continue
        value = read_text(Path(entry.path))
        if value is not None:
            attributes[entry.name] = value
    attributes.update(driver_details(directory))
    return attributes
