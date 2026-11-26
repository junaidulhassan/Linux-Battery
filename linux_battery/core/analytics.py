from dataclasses import dataclass, field

RATED_CYCLES = 1000
GRADES = ((90, "Excellent", "success"), (80, "Good", "success"), (65, "Fair", "warning"), (50, "Worn", "warning"), (0, "Replace soon", "error"))


@dataclass
class HealthFactor:
    label: str
    score: float
    detail: str


@dataclass
class HealthAssessment:
    score: float = None
    grade: str = "Unknown"
    tone: str = "neutral"
    factors: list = field(default_factory=list)
    tips: list = field(default_factory=list)


def clamp(value, low=0.0, high=100.0):
    return max(low, min(high, value))


def grade_for(score):
    for threshold, grade, tone in GRADES:
        if score >= threshold:
            return grade, tone
    return GRADES[-1][1], GRADES[-1][2]


def assess_health(battery, statistics=None, power_profile=None, on_battery=False):
    assessment = HealthAssessment()
    if not battery:
        return assessment
    weighted = []
    health = battery.health_percent
    if health is not None:
        weighted.append((0.7, clamp(health)))
        assessment.factors.append(HealthFactor("Capacity", clamp(health), f"{health:.1f}% of design capacity remains"))
    if battery.cycle_count:
        cycle_score = clamp(100 - battery.cycle_count / RATED_CYCLES * 100)
        weighted.append((0.2, cycle_score))
        assessment.factors.append(HealthFactor("Cycles", cycle_score, f"{battery.cycle_count} of ~{RATED_CYCLES} rated cycles used"))
    if battery.temperature is not None:
        temperature_score = clamp(100 - max(0.0, battery.temperature - 35) * 4)
        weighted.append((0.1, temperature_score))
        assessment.factors.append(HealthFactor("Temperature", temperature_score, f"Running at {battery.temperature:.1f} °C"))
    if weighted:
        total_weight = sum(weight for weight, _ in weighted)
        assessment.score = sum(weight * score for weight, score in weighted) / total_weight
        assessment.grade, assessment.tone = grade_for(assessment.score)
    assessment.tips = build_tips(battery, statistics, power_profile, on_battery)
    return assessment


def build_tips(battery, statistics, power_profile, on_battery):
    tips = []
    limit = battery.charge_end_threshold
    if battery.thresholds_supported and limit is not None and limit <= 85:
        tips.append(("emblem-default-symbolic", f"Charging stops at {limit}%, which slows battery aging."))
    elif battery.thresholds_supported:
        tips.append(("dialog-information-symbolic", "If you're usually plugged in, set a charge limit of about 80% to make the battery last longer."))
    if statistics and statistics.seconds_near_full_on_ac > 6 * 3600 and (limit is None or limit > 90):
        tips.append(("dialog-information-symbolic", "The battery spent many hours near 100% on AC. Staying full wears lithium cells faster."))
    if statistics and statistics.deep_discharges >= 3:
        tips.append(("dialog-warning-symbolic", f"{statistics.deep_discharges} deep discharges below 20% recently. Charging earlier is gentler on the battery."))
    if battery.temperature is not None and battery.temperature >= 40:
        tips.append(("dialog-warning-symbolic", "The battery is warm. Keep the vents clear, and avoid charging under heavy load."))
    health = battery.health_percent
    if health is not None and health < 70:
        tips.append(("dialog-warning-symbolic", "Capacity is below 70% of design. Consider budgeting for a replacement."))
    if on_battery and power_profile == "performance":
        tips.append(("power-profile-balanced-symbolic", "You're using the Performance profile on battery. Switch to Balanced or Power Saver for longer runtime."))
    if not tips:
        tips.append(("emblem-default-symbolic", "Your battery is in good shape. Keep up your current charging habits."))
    return tips


def charging_speed(watts):
    if watts is None or watts <= 0.2:
        return None
    if watts < 7.5:
        return "Trickle"
    if watts <= 30:
        return "Standard"
    if watts <= 65:
        return "Fast"
    return "Rapid"


def battery_state_title(battery, ac_online):
    if not battery:
        return "No battery detected"
    status = battery.status
    if status == "Charging":
        return "Charging"
    if status == "Discharging":
        return "On battery"
    if status == "Full":
        return "Fully charged"
    if status == "Not charging":
        start = battery.charge_start_threshold
        if ac_online and start is not None and battery.percent is not None and battery.percent >= start:
            return "Charge limit reached"
        return "Plugged in, not charging" if ac_online else "Not charging"
    return status
