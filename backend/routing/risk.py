"""Weather risk rules. Pure functions, no network or Django."""
from enum import IntEnum


class Level(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4


def wind_level(mph, load_lb):
    if mph >= 55:
        return Level.NO_TRAVEL
    if mph >= 45:
        return Level.NO_TRAVEL if load_lb > 30_000 else Level.SEVERE
    if mph >= 35:
        return Level.SEVERE if load_lb > 40_000 else Level.HIGH
    if mph >= 25:
        return Level.MODERATE
    return Level.LOW


def _precip_level(rate, moderate, high, severe, no_travel_above):
    # A shared boundary (e.g. 0.25) goes to the higher band. The top band is strictly ">".
    if rate > no_travel_above:
        return Level.NO_TRAVEL
    if rate >= severe:
        return Level.SEVERE
    if rate >= high:
        return Level.HIGH
    if rate >= moderate:
        return Level.MODERATE
    return Level.LOW


def rain_level(in_per_hr):
    return _precip_level(in_per_hr, 0.10, 0.25, 0.50, 1.00)


def snow_level(in_per_hr):
    return _precip_level(in_per_hr, 0.5, 1.0, 2.0, 3.0)


def classify(wind, rain, snow, load_lb):
    """Overall level is the worst of the three conditions."""
    return max(wind_level(wind, load_lb), rain_level(rain), snow_level(snow))
