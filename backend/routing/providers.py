import os
from datetime import datetime, timezone

import requests
from django.core.cache import cache

TIMEOUT = 30
METERS_PER_MILE = 1609.344
KG_PER_LB = 0.45359237
EMPTY_TRUCK_LB = 35_000  # assumption: tractor plus empty trailer


class ProviderError(Exception):
    pass


def _get(url, **kwargs):
    try:
        response = requests.get(url, timeout=TIMEOUT, **kwargs)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        # The raw exception can contain the API key, so it is not passed on.
        raise ProviderError(f"Request to {url.split('/')[2]} failed") from exc


def geocode(place):
    found = _get("https://nominatim.openstreetmap.org/search",
                 params={"q": place, "format": "json", "limit": 1},
                 headers={"User-Agent": "weather-truck-routing/0.1"})
    if not found:
        raise ProviderError(f"Location not found: {place}")
    return float(found[0]["lat"]), float(found[0]["lon"])


def routes(origin, destination, departure, load_lb):
    key = os.getenv("TOMTOM_API_KEY")
    if not key:
        raise ProviderError("TOMTOM_API_KEY is not set")
    params = {
        "key": key, "travelMode": "truck", "vehicleCommercial": "true",
        "maxAlternatives": 2,
        "vehicleWeight": round((load_lb + EMPTY_TRUCK_LB) * KG_PER_LB),
    }
    if departure > datetime.now(timezone.utc):  # TomTom rejects past times
        params["departAt"] = departure.isoformat(timespec="seconds")
    data = _get("https://api.tomtom.com/routing/1/calculateRoute/"
                "%f,%f:%f,%f/json" % (*origin, *destination), params=params)
    result = [{
        "points": [(p["latitude"], p["longitude"]) for leg in r["legs"] for p in leg["points"]],
        "miles": r["summary"]["lengthInMeters"] / METERS_PER_MILE,
        "hours": r["summary"]["travelTimeInSeconds"] / 3600,
    } for r in data.get("routes", [])]
    if not result:
        raise ProviderError("No truck route found")
    return result


def download_forecasts(keys):
    """Asks Open-Meteo for up to 100 places in one request."""
    latitudes = []
    longitudes = []
    for key in keys:
        latitude, longitude = key.removeprefix("weather:").split(",")
        latitudes.append(latitude)
        longitudes.append(longitude)

    data = _get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": ",".join(latitudes),
        "longitude": ",".join(longitudes),
        "hourly": "wind_speed_10m,rain,showers,snowfall",
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timeformat": "unixtime",
        "forecast_days": 16,
    })

    # For a single place the API returns one object, not a list
    if not isinstance(data, list):
        data = [data]

    forecasts = {}
    for key, place in zip(keys, data):
        forecasts[key] = place["hourly"]
    return forecasts


def forecast(points):
    """return the hourly forecast for each (latitude, longitude) point."""
    keys = ["weather:%.2f,%.2f" % point for point in points]

    # Use what is already cached, and download only the rest
    found = cache.get_many(keys)
    missing = list(dict.fromkeys(key for key in keys if key not in found))

    for start in range(0, len(missing), 100):
        new_forecasts = download_forecasts(missing[start:start + 100])
        cache.set_many(new_forecasts, 30 * 60)  # keep for 30 minutes
        found.update(new_forecasts)

    return [found[key] for key in keys]


def weather_at(hourly, when):
    """return (wind -> mph, rain -> in/hr, snow -> in/hr), or None if no forecast."""
    wanted_time = when.timestamp()

    # Rain and snow at hour T cover the hour ending at T, so take the next entry
    for index, time in enumerate(hourly["time"]):
        if time >= wanted_time:
            wind = hourly["wind_speed_10m"][index]
            rain = hourly["rain"][index]
            showers = hourly["showers"][index]
            snow = hourly["snowfall"][index]

            if None in (wind, rain, showers, snow):
                return None
            return wind, rain + showers, snow

    return None


def add_weather(checkpoints):
    """Adds wind, rain and snow to every checkpoint, using its arrival time."""
    points = [(c["lat"], c["lon"]) for c in checkpoints]

    for checkpoint, hourly in zip(checkpoints, forecast(points)):
        weather = weather_at(hourly, checkpoint["eta"])
        if weather is None:
            raise ProviderError("The trip runs past the available weather forecast")
        checkpoint["wind"], checkpoint["rain"], checkpoint["snow"] = weather
