import os
import platform
import time
from dataclasses import dataclass
from pathlib import Path

from linux_battery.core.power_supply import read_text

HWMON_ROOT = Path("/sys/class/hwmon")
BACKLIGHT_ROOT = Path("/sys/class/backlight")
POWERCAP_ROOT = Path("/sys/class/powercap")
CPU_SENSOR_NAMES = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz")


@dataclass
class SystemMetrics:
    cpu_temperature: float = None
    cpu_frequency_mhz: float = None
    load_average: tuple = None
    brightness_percent: float = None
    cpu_package_power: float = None


def find_cpu_sensor():
    try:
        directories = list(HWMON_ROOT.iterdir())
    except OSError:
        return None
    by_name = {read_text(directory / "name"): directory for directory in directories}
    for name in CPU_SENSOR_NAMES:
        if name in by_name:
            return by_name[name] / "temp1_input"
    return None


def find_backlight():
    try:
        directories = sorted(BACKLIGHT_ROOT.iterdir())
    except OSError:
        return None
    return directories[0] if directories else None


def average_cpu_frequency():
    text = read_text(Path("/proc/cpuinfo"))
    if not text:
        return None
    frequencies = []
    for line in text.splitlines():
        if line.startswith("cpu MHz"):
            try:
                frequencies.append(float(line.split(":", 1)[1]))
            except ValueError:
                continue
    return sum(frequencies) / len(frequencies) if frequencies else None


class RaplMeter:
    def __init__(self):
        self.domains = []
        self.restricted = False
        self.previous = {}
        self.discover()

    def discover(self):
        try:
            directories = sorted(POWERCAP_ROOT.glob("intel-rapl:*"))
        except OSError:
            return
        for directory in directories:
            energy_file = directory / "energy_uj"
            if not energy_file.exists():
                continue
            if not os.access(energy_file, os.R_OK):
                self.restricted = True
                continue
            name = read_text(directory / "name") or directory.name
            maximum = read_text(directory / "max_energy_range_uj")
            self.domains.append((name, energy_file, int(maximum) if maximum and maximum.isdigit() else 2**32))

    @property
    def available(self):
        return bool(self.domains)

    def sample(self):
        readings = {}
        now = time.monotonic()
        for name, energy_file, maximum in self.domains:
            text = read_text(energy_file)
            if not text or not text.isdigit():
                continue
            energy = int(text)
            previous = self.previous.get(energy_file)
            self.previous[energy_file] = (energy, now)
            if previous is None:
                continue
            delta_energy = energy - previous[0]
            if delta_energy < 0:
                delta_energy += maximum
            elapsed = now - previous[1]
            if elapsed > 0:
                readings[name] = delta_energy / elapsed / 1_000_000
        return readings


class SystemMonitor:
    def __init__(self):
        self.cpu_sensor = find_cpu_sensor()
        self.backlight = find_backlight()
        self.rapl = RaplMeter()

    def brightness(self):
        if not self.backlight:
            return None
        current = read_text(self.backlight / "actual_brightness") or read_text(self.backlight / "brightness")
        maximum = read_text(self.backlight / "max_brightness")
        try:
            return int(current) / int(maximum) * 100
        except (TypeError, ValueError, ZeroDivisionError):
            return None

    def cpu_temperature(self):
        if not self.cpu_sensor:
            return None
        text = read_text(self.cpu_sensor)
        try:
            return int(text) / 1000
        except (TypeError, ValueError):
            return None

    def sample(self):
        rapl = self.rapl.sample() if self.rapl.available else {}
        package = rapl.get("package-0")
        if package is None and rapl:
            package = max(rapl.values())
        return SystemMetrics(
            cpu_temperature=self.cpu_temperature(),
            cpu_frequency_mhz=average_cpu_frequency(),
            load_average=os.getloadavg(),
            brightness_percent=self.brightness(),
            cpu_package_power=package,
        )


def static_system_details():
    def dmi(field_name):
        return read_text(Path("/sys/class/dmi/id") / field_name)

    cpu_model = None
    cpuinfo = read_text(Path("/proc/cpuinfo")) or ""
    for line in cpuinfo.splitlines():
        if line.startswith("model name"):
            cpu_model = line.split(":", 1)[1].strip()
            break
    distribution = None
    os_release = read_text(Path("/etc/os-release")) or ""
    for line in os_release.splitlines():
        if line.startswith("PRETTY_NAME="):
            distribution = line.split("=", 1)[1].strip('"')
    uptime_text = read_text(Path("/proc/uptime"))
    uptime_seconds = float(uptime_text.split()[0]) if uptime_text else None
    return {
        "Manufacturer": dmi("sys_vendor"),
        "Product": dmi("product_name"),
        "Firmware": " ".join(filter(None, [dmi("bios_vendor"), dmi("bios_version"), dmi("bios_date")])) or None,
        "Operating system": distribution,
        "Kernel": platform.release(),
        "Processor": cpu_model,
        "Logical CPUs": str(os.cpu_count()),
        "Uptime seconds": uptime_seconds,
    }
