import csv
import html
import json
import time

from linux_battery import APP_NAME, AUTHOR, VERSION
from linux_battery.core import formatting

EXPORT_COLUMNS = ("timestamp", "percent", "energy_wh", "energy_full_wh", "power_w", "voltage_v", "current_a", "temperature_c", "status", "ac_online")


def export_csv(store, path, since=0):
    rows = store.export_rows(since)
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("iso_time",) + EXPORT_COLUMNS)
        for row in rows:
            writer.writerow((time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(row[0])),) + tuple(row))
    return len(rows)


def export_json(store, snapshot, path, since=0):
    rows = store.export_rows(since)
    battery = snapshot.battery if snapshot else None
    document = {
        "generator": f"{APP_NAME} {VERSION} by {AUTHOR}",
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "battery": battery.raw if battery else None,
        "adapters": [adapter.raw for adapter in snapshot.adapters] if snapshot else [],
        "samples": [dict(zip(EXPORT_COLUMNS, row)) for row in rows],
        "events": [{"timestamp": ts, "kind": kind, "detail": detail} for ts, kind, detail in store.events(since, limit=100000)],
        "capacity": [
            {"day": day, "energy_full_wh": full, "energy_full_design_wh": design, "cycle_count": cycles}
            for day, full, design, cycles in store.capacity_trend()
        ],
    }
    with open(path, "w") as handle:
        json.dump(document, handle, indent=2)
    return len(rows)


def svg_line_chart(points, color, unit, width=720, height=200, y_min=None, y_max=None):
    if len(points) < 2:
        return '<p class="empty">Not enough data yet.</p>'
    times = [point[0] for point in points]
    values = [point[1] for point in points]
    low = min(values) if y_min is None else y_min
    high = max(values) if y_max is None else y_max
    if high - low < 1e-6:
        high = low + 1
    left, right, top, bottom = 48, 12, 12, 28
    plot_width, plot_height = width - left - right, height - top - bottom
    start, end = times[0], times[-1]
    span = max(end - start, 1)

    def x(timestamp):
        return left + (timestamp - start) / span * plot_width

    def y(value):
        return top + (1 - (value - low) / (high - low)) * plot_height

    line = " ".join(f"{x(t):.1f},{y(v):.1f}" for t, v in points)
    area = f"{x(start):.1f},{top + plot_height} {line} {x(end):.1f},{top + plot_height}"
    grid = []
    for index in range(5):
        value = low + (high - low) * index / 4
        grid.append(
            f'<line x1="{left}" x2="{width - right}" y1="{y(value):.1f}" y2="{y(value):.1f}" class="grid"/>'
            f'<text x="{left - 6}" y="{y(value) + 4:.1f}" text-anchor="end">{value:.1f}</text>'
        )
    labels = []
    for index in range(5):
        timestamp = start + span * index / 4
        anchor = "start" if index == 0 else "end" if index == 4 else "middle"
        labels.append(f'<text x="{x(timestamp):.1f}" y="{height - 8}" text-anchor="{anchor}">{formatting.clock(timestamp, span)}</text>')
    return (
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(unit)} over time">'
        f'{"".join(grid)}<polygon points="{area}" fill="{color}" fill-opacity="0.15"/>'
        f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/>'
        f'{"".join(labels)}<text x="{left}" y="10" class="unit">{html.escape(unit)}</text></svg>'
    )


def export_report(store, snapshot, assessment, system_details, path):
    battery = snapshot.battery
    now = time.time()
    week = store.series(now - 7 * 86400, now, 400)
    statistics = store.statistics(now - 7 * 86400)

    def row(label, value):
        return f"<tr><th>{html.escape(label)}</th><td>{html.escape(str(value))}</td></tr>"

    battery_rows = ""
    if battery:
        battery_rows = "".join([
            row("Manufacturer", formatting.text_or_dash(battery.manufacturer)),
            row("Model", formatting.text_or_dash(battery.model)),
            row("Serial", formatting.text_or_dash(battery.serial)),
            row("Technology", formatting.text_or_dash(battery.technology)),
            row("Design capacity", formatting.number(battery.energy_full_design, 2, "Wh")),
            row("Full charge capacity", formatting.number(battery.energy_full, 2, "Wh")),
            row("Health", formatting.number(battery.health_percent, 1, "%")),
            row("Wear", formatting.number(battery.wear_percent, 1, "%")),
            row("Cycle count", battery.cycle_count or "Not reported by firmware"),
            row("Current charge", formatting.number(battery.percent, 0, "%")),
            row("Status", battery.status),
            row("Voltage", formatting.number(battery.voltage, 3, "V")),
            row("Charge thresholds", f"{battery.charge_start_threshold}% to {battery.charge_end_threshold}%" if battery.thresholds_supported else "Not supported"),
        ])
    usage_rows = "".join([
        row("Time on battery (7 days)", formatting.duration_seconds(statistics.battery_seconds)),
        row("Time on AC (7 days)", formatting.duration_seconds(statistics.ac_seconds)),
        row("Energy discharged", formatting.number(statistics.energy_discharged, 1, "Wh")),
        row("Energy charged", formatting.number(statistics.energy_charged, 1, "Wh")),
        row("Average discharge rate", formatting.number(statistics.average_discharge_rate, 1, "W")),
        row("Average charge rate", formatting.number(statistics.average_charge_rate, 1, "W")),
        row("Deep discharges (<20%)", statistics.deep_discharges),
    ])
    system_rows = "".join(row(key, value) for key, value in system_details.items() if value and key != "Uptime seconds")
    adapter_rows = "".join(
        row(adapter.display_name, ("Connected" if adapter.online else "Disconnected") + (f", up to {adapter.max_power:.0f} W" if adapter.max_power else ""))
        for adapter in snapshot.adapters
    )
    tips = "".join(f"<li>{html.escape(text)}</li>" for _, text in assessment.tips)
    capacity_points = []
    for day, full, design, _ in store.capacity_trend():
        if full and design:
            capacity_points.append((time.mktime(time.strptime(day, "%Y-%m-%d")), full / design * 100))
    score = f"{assessment.score:.0f}" if assessment.score is not None else formatting.DASH
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Battery Report</title>
<style>
:root {{ --bg:#fafafb; --card:#ffffff; --fg:#1e1e24; --muted:#6b6b76; --line:#e4e4ea; --accent:#3584e4; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#1d1d20; --card:#29292d; --fg:#f2f2f4; --muted:#a6a6b0; --line:#3a3a40; --accent:#78aeed; }} }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 Cantarell, "Ubuntu", system-ui, sans-serif; }}
main {{ max-width:860px; margin:0 auto; padding:32px 16px 64px; }}
h1 {{ margin:0; font-size:28px; }} h2 {{ font-size:18px; margin:0 0 12px; }}
.meta {{ color:var(--muted); margin:4px 0 24px; }}
section {{ background:var(--card); border:1px solid var(--line); border-radius:14px; padding:20px; margin-bottom:16px; }}
.score {{ display:flex; gap:20px; align-items:center; }}
.score b {{ font-size:48px; line-height:1; font-variant-numeric:tabular-nums; }}
table {{ width:100%; border-collapse:collapse; }} th,td {{ text-align:left; padding:7px 0; border-bottom:1px solid var(--line); }}
th {{ color:var(--muted); font-weight:500; width:45%; }} td {{ font-variant-numeric:tabular-nums; }}
svg {{ width:100%; height:auto; }} svg text {{ fill:var(--muted); font-size:11px; }} svg .grid {{ stroke:var(--line); }}
svg .unit {{ font-weight:600; }} .empty {{ color:var(--muted); }}
@media print {{ body {{ background:#fff; }} section {{ break-inside:avoid; }} }}
</style></head><body><main>
<h1>Battery Report</h1>
<p class="meta">Generated {time.strftime("%B %d, %Y at %H:%M")} by {APP_NAME} {VERSION}, created by {AUTHOR}. Use your browser's Print command to save as PDF.</p>
<section class="score"><b>{score}</b><div><h2>Health score: {html.escape(assessment.grade)}</h2><ul>{tips}</ul></div></section>
<section><h2>Battery</h2><table>{battery_rows}</table></section>
<section><h2>Charge level, last 7 days</h2>{svg_line_chart(week["percent"], "#3584e4", "%", y_min=0, y_max=100)}</section>
<section><h2>Power draw, last 7 days</h2>{svg_line_chart(week["power"], "#e66100", "W", y_min=0)}</section>
<section><h2>Capacity health trend</h2>{svg_line_chart(capacity_points, "#26a269", "% of design")}</section>
<section><h2>Usage, last 7 days</h2><table>{usage_rows}</table></section>
<section><h2>Power adapters</h2><table>{adapter_rows}</table></section>
<section><h2>System</h2><table>{system_rows}</table></section>
</main></body></html>"""
    with open(path, "w") as handle:
        handle.write(document)
