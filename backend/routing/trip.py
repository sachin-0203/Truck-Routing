"""Checkpoints, ETAs, route summaries and recommendation. No network."""
from datetime import timedelta
from math import asin, cos, radians, sin, sqrt

from .risk import Level, classify


def miles_between(a, b):
    lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 3958.8 * asin(sqrt(h))


def checkpoints(points, total_miles, hours, departure, interval):
    """Points every `interval` miles, plus both ends. ETA assumes a constant average speed."""
    legs = [miles_between(a, b) for a, b in zip(points, points[1:])]
    # Match the straight-line sum to the routing API's road distance.
    scale = total_miles / sum(legs) if sum(legs) else 0

    def make(mile, point):
        eta = departure + timedelta(hours=hours * (mile / total_miles if total_miles else 0))
        return {"mile": round(mile, 1), "lat": point[0], "lon": point[1], "eta": eta}

    result = [make(0, points[0])]
    travelled, target = 0.0, interval
    for (a, b), leg in zip(zip(points, points[1:]), legs):
        length = leg * scale
        while length and target <= travelled + length and target < total_miles - 0.5:
            f = (target - travelled) / length
            result.append(make(target, (a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]))))
            target += interval
        travelled += length
    result.append(make(total_miles, points[-1]))
    return result


def summarize(cps, load_lb, hours):
    """Adds a level to each checkpoint. Each segment takes the worse of its two ends."""
    for cp in cps:
        cp["level"] = classify(cp["wind"], cp["rain"], cp["snow"], load_lb)
    miles = {level: 0.0 for level in Level}
    for a, b in zip(cps, cps[1:]):
        miles[max(a["level"], b["level"])] += b["mile"] - a["mile"]
    total = sum(miles.values())
    average = sum(level * m for level, m in miles.items()) / total if total else float(cps[0]["level"])
    return {
        "miles_by_level": {level.name: round(m, 1) for level, m in miles.items()},
        "average_risk": round(average, 3),
        "duration_hours": round(hours, 2),
        "worst_level": max(cp["level"] for cp in cps).name,
    }


def rank_key(summary):
    miles = summary["miles_by_level"]
    # NO_TRAVEL is not in the brief's ranking list; it must still count as worst.
    return (miles["NO_TRAVEL"], miles["SEVERE"], miles["HIGH"],
            summary["average_risk"], summary["duration_hours"])
