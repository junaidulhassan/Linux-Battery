import bisect
import fcntl
import sqlite3
import threading
import time
from dataclasses import dataclass

from linux_battery.core.settings import DATA_DIR

DATABASE_FILE = DATA_DIR / "history.db"
LOCK_FILE = DATA_DIR / "recorder.lock"
GAP_TOLERANCE_SECONDS = 300

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    ts INTEGER PRIMARY KEY,
    percent REAL,
    energy REAL,
    energy_full REAL,
    power REAL,
    voltage REAL,
    current REAL,
    temperature REAL,
    status TEXT,
    ac_online INTEGER
);
CREATE TABLE IF NOT EXISTS events (
    ts INTEGER NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS capacity (
    day TEXT PRIMARY KEY,
    energy_full REAL,
    energy_full_design REAL,
    cycle_count INTEGER
);
"""

SERIES_COLUMNS = ("percent", "power", "voltage", "current", "temperature", "energy")


@dataclass
class UsageStatistics:
    battery_seconds: float = 0.0
    ac_seconds: float = 0.0
    energy_discharged: float = 0.0
    energy_charged: float = 0.0
    charging_seconds: float = 0.0
    lowest_percent: float = None
    highest_percent: float = None
    deep_discharges: int = 0
    seconds_near_full_on_ac: float = 0.0
    sample_count: int = 0

    @property
    def average_discharge_rate(self):
        hours = self.battery_seconds / 3600
        return self.energy_discharged / hours if hours > 0.05 else None

    @property
    def average_charge_rate(self):
        hours = self.charging_seconds / 3600
        return self.energy_charged / hours if hours > 0.05 else None

    @property
    def battery_share(self):
        total = self.battery_seconds + self.ac_seconds
        return self.battery_seconds / total if total > 0 else None


class RecorderLock:
    def __init__(self, path=LOCK_FILE):
        self.path = path
        self.handle = None

    @property
    def held(self):
        return self.handle is not None

    def acquire(self):
        if self.handle:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self.handle = handle
        return True

    def release(self):
        if self.handle:
            fcntl.flock(self.handle, fcntl.LOCK_UN)
            self.handle.close()
            self.handle = None


class HistoryStore:
    def __init__(self, path=DATABASE_FILE):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.connection = sqlite3.connect(path, timeout=5, check_same_thread=False)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=NORMAL")
        self.connection.executescript(SCHEMA)
        self.connection.commit()

    def execute(self, statement, parameters=()):
        with self.lock:
            cursor = self.connection.execute(statement, parameters)
            rows = cursor.fetchall()
            self.connection.commit()
            return rows

    def is_empty(self):
        return not self.execute("SELECT 1 FROM samples LIMIT 1")

    def add_sample(self, snapshot):
        battery = snapshot.battery
        if not battery:
            return
        self.execute(
            "INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                int(snapshot.timestamp), battery.percent, battery.energy_now, battery.energy_full,
                battery.power, battery.voltage, battery.current, battery.temperature,
                battery.status, int(snapshot.ac_online),
            ),
        )

    def add_samples(self, rows):
        with self.lock:
            self.connection.executemany("INSERT OR IGNORE INTO samples VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
            self.connection.commit()

    def add_event(self, kind, detail=None, timestamp=None):
        self.execute("INSERT INTO events VALUES (?,?,?)", (int(timestamp or time.time()), kind, detail))

    def record_capacity(self, battery):
        if not battery or not battery.energy_full:
            return
        self.execute(
            "INSERT OR REPLACE INTO capacity VALUES (date('now','localtime'),?,?,?)",
            (battery.energy_full, battery.energy_full_design, battery.cycle_count),
        )

    def series(self, since, until=None, max_points=720):
        until = until or time.time()
        bucket = max(1, int((until - since) / max_points))
        rows = self.execute(
            f"""SELECT (ts / {bucket}) * {bucket} AS t, AVG(percent), AVG(power), AVG(voltage),
                AVG(current), AVG(temperature), AVG(energy)
                FROM samples WHERE ts >= ? AND ts <= ? GROUP BY ts / {bucket} ORDER BY t""",
            (int(since), int(until)),
        )
        series = {column: [] for column in SERIES_COLUMNS}
        for row in rows:
            timestamp = row[0]
            for index, column in enumerate(SERIES_COLUMNS, start=1):
                if row[index] is not None:
                    series[column].append((timestamp, row[index]))
        return series

    def recent_rows(self, seconds):
        return self.execute(
            "SELECT ts, percent, power, voltage, current, temperature FROM samples WHERE ts >= ? ORDER BY ts",
            (int(time.time() - seconds),),
        )

    def events(self, since=0, kinds=None, limit=50):
        if kinds:
            placeholders = ",".join("?" for _ in kinds)
            return self.execute(
                f"SELECT ts, kind, detail FROM events WHERE ts >= ? AND kind IN ({placeholders}) ORDER BY ts DESC LIMIT ?",
                (int(since), *kinds, limit),
            )
        return self.execute("SELECT ts, kind, detail FROM events WHERE ts >= ? ORDER BY ts DESC LIMIT ?", (int(since), limit))

    def capacity_trend(self):
        return self.execute("SELECT day, energy_full, energy_full_design, cycle_count FROM capacity ORDER BY day")

    def first_timestamp(self):
        rows = self.execute("SELECT MIN(ts) FROM samples")
        return rows[0][0] if rows and rows[0][0] else None

    def statistics(self, since):
        rows = self.execute(
            "SELECT ts, percent, power, status, ac_online, energy FROM samples WHERE ts >= ? ORDER BY ts",
            (int(since),),
        )
        statistics = UsageStatistics(sample_count=len(rows))
        previous = None
        in_deep_discharge = False
        for row in rows:
            timestamp, percent, _, _, ac_online, _ = row
            if percent is not None:
                statistics.lowest_percent = percent if statistics.lowest_percent is None else min(statistics.lowest_percent, percent)
                statistics.highest_percent = percent if statistics.highest_percent is None else max(statistics.highest_percent, percent)
                if percent < 20 and not ac_online and not in_deep_discharge:
                    statistics.deep_discharges += 1
                    in_deep_discharge = True
                elif percent >= 30 or ac_online:
                    in_deep_discharge = False
            if previous is not None:
                elapsed = timestamp - previous[0]
                if 0 < elapsed <= GAP_TOLERANCE_SECONDS:
                    previous_status, previous_ac, previous_power = previous[3], previous[4], previous[2] or 0.0
                    if previous_ac:
                        statistics.ac_seconds += elapsed
                        if previous[1] is not None and previous[1] >= 95:
                            statistics.seconds_near_full_on_ac += elapsed
                    else:
                        statistics.battery_seconds += elapsed
                    if previous_status == "Discharging":
                        statistics.energy_discharged += previous_power * elapsed / 3600
                    elif previous_status == "Charging":
                        statistics.energy_charged += previous_power * elapsed / 3600
                        statistics.charging_seconds += elapsed
            previous = row
        return statistics

    def prune(self, retention_days):
        cutoff = int(time.time() - retention_days * 86400)
        self.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
        self.execute("DELETE FROM events WHERE ts < ?", (cutoff,))

    def import_upower_history(self, client, battery_path, battery=None):
        if not client or not battery_path:
            return 0
        span = 7 * 86400
        charge = client.history(battery_path, "charge", span, 2000)
        rate = client.history(battery_path, "rate", span, 2000)
        if not charge:
            return 0
        rates = dict((int(timestamp), value) for timestamp, value, _ in rate)
        rate_times = sorted(rates)
        state_names = {1: "Charging", 2: "Discharging", 3: "Empty", 4: "Full", 5: "Not charging", 6: "Discharging"}
        energy_full = battery.energy_full if battery else None
        rows = []
        for timestamp, percent, state in charge:
            if percent <= 0 or state == 0:
                continue
            timestamp = int(timestamp)
            power = None
            index = bisect.bisect_left(rate_times, timestamp)
            candidates = [rate_times[position] for position in (index - 1, index) if 0 <= position < len(rate_times)]
            if candidates:
                nearest = min(candidates, key=lambda value: abs(value - timestamp))
                if abs(nearest - timestamp) <= 120:
                    power = rates[nearest]
            status = state_names.get(state, "Unknown")
            energy = energy_full * percent / 100 if energy_full else None
            rows.append((timestamp, percent, energy, energy_full, power, None, None, None, status,
                         int(status in ("Charging", "Full", "Not charging"))))
        self.add_samples(rows)
        return len(rows)

    def export_rows(self, since=0):
        return self.execute(
            "SELECT ts, percent, energy, energy_full, power, voltage, current, temperature, status, ac_online "
            "FROM samples WHERE ts >= ? ORDER BY ts",
            (int(since),),
        )
