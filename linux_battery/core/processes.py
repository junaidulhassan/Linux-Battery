import os
from dataclasses import dataclass

PROC = "/proc"


@dataclass
class ProcessUsage:
    name: str
    count: int
    cpu_percent: float
    share: float


def read_total_jiffies():
    with open(f"{PROC}/stat", "rb") as handle:
        fields = handle.readline().split()[1:]
    return sum(int(value) for value in fields[:8])


def read_process_ticks():
    ticks = {}
    for entry in os.scandir(PROC):
        if not entry.name.isdigit():
            continue
        try:
            with open(f"{PROC}/{entry.name}/stat", "rb") as handle:
                data = handle.read()
        except OSError:
            continue
        open_index = data.find(b"(")
        close_index = data.rfind(b")")
        if open_index < 0 or close_index < 0:
            continue
        name = data[open_index + 1:close_index].decode(errors="replace")
        fields = data[close_index + 2:].split()
        try:
            ticks[int(entry.name)] = (name, int(fields[11]) + int(fields[12]))
        except (IndexError, ValueError):
            continue
    return ticks


class ProcessSampler:
    def __init__(self):
        self.cpu_count = os.cpu_count() or 1
        self.previous_total = None
        self.previous_ticks = {}

    def sample(self, limit=8):
        total = read_total_jiffies()
        ticks = read_process_ticks()
        previous_total, previous_ticks = self.previous_total, self.previous_ticks
        self.previous_total, self.previous_ticks = total, ticks
        if previous_total is None or total <= previous_total:
            return []
        elapsed = total - previous_total
        grouped = {}
        for pid, (name, value) in ticks.items():
            before = previous_ticks.get(pid)
            if before is None or before[0] != name:
                continue
            delta = value - before[1]
            if delta <= 0:
                continue
            busy, count = grouped.get(name, (0, 0))
            grouped[name] = (busy + delta, count + 1)
        busy_total = sum(busy for busy, _ in grouped.values())
        if busy_total <= 0:
            return []
        usages = [
            ProcessUsage(
                name=name,
                count=count,
                cpu_percent=busy / elapsed * self.cpu_count * 100,
                share=busy / busy_total,
            )
            for name, (busy, count) in grouped.items()
        ]
        usages.sort(key=lambda usage: usage.share, reverse=True)
        return usages[:limit]
