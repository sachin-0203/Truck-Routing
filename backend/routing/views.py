from datetime import timedelta
from datetime import timezone as dt_timezone

from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import heatmap, providers, trip


class TripRequest(serializers.Serializer):
    origin = serializers.CharField(max_length=200)
    destination = serializers.CharField(max_length=200)
    departure = serializers.DateTimeField()
    load_lb = serializers.IntegerField(min_value=0, max_value=80_000)
    interval = serializers.ChoiceField(choices=[10, 25, 50], default=25)

    def validate_departure(self, value):
        now = timezone.now()
        if not now - timedelta(hours=1) <= value <= now + timedelta(days=14):
            raise serializers.ValidationError("Choose a time between now and 14 days ahead.")
        return value


WEATHER_FIELDS = ("time", "wind_speed_10m", "rain", "showers", "snowfall")
FORECAST_DAYS = 16  # how far ahead Open-Meteo forecasts


class FoundRoute(serializers.Serializer):
    """A route from step 1, sent back by the browser in step 2."""
    points = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
        min_length=2)
    miles = serializers.FloatField(min_value=0)
    hours = serializers.FloatField(min_value=0)


class WeatherRequest(TripRequest):
    routes = FoundRoute(many=True, allow_empty=False)
    forecasts = serializers.DictField()

    def validate_forecasts(self, value):
        """Checks the shape of Open-Meteo's hourly data, so bad input gives a 400, not a crash."""
        for hourly in value.values():
            if not isinstance(hourly, dict) or not all(
                    isinstance(hourly.get(field), list) for field in WEATHER_FIELDS):
                raise serializers.ValidationError("Weather data is not in the expected format.")
            if len({len(hourly[field]) for field in WEATHER_FIELDS}) != 1:
                raise serializers.ValidationError("Weather data is not in the expected format.")
            for field in WEATHER_FIELDS:
                for number in hourly[field]:
                    if not (number is None or (isinstance(number, (int, float))
                                               and not isinstance(number, bool))):
                        raise serializers.ValidationError("Weather data is not in the expected format.")
        return value


def build_routes(found, data):
    """Adds checkpoints with arrival times to each route from TomTom."""
    routes = []
    for route in found:
        checkpoints = trip.checkpoints(route["points"], route["miles"], route["hours"],
                                       data["departure"], data["interval"])
        routes.append({
            "path": route["points"],
            "miles": round(route["miles"], 1),
            "hours": route["hours"],
            "checkpoints": checkpoints,
            "departure": data["departure"],
        })
    return routes


def weather_needed(routes, departure):
    """The places and the UTC hours the browser must download from Open-Meteo."""
    places = {providers.weather_key(c["lat"], c["lon"])
              for route in routes for c in route["checkpoints"]}
    places.update(providers.weather_key(*centre) for centre in heatmap.find_squares(routes))

    last_eta = max(c["eta"] for route in routes for c in route["checkpoints"])
    first = departure.astimezone(dt_timezone.utc).replace(minute=0, second=0, microsecond=0)
    last = max(last_eta, departure + timedelta(hours=heatmap.LAST_HOUR)) + timedelta(hours=2)
    forecast_end = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0) \
        + timedelta(days=FORECAST_DAYS) - timedelta(hours=1)
    last = min(last.astimezone(dt_timezone.utc), forecast_end).replace(minute=0, second=0, microsecond=0)
    return {"places": sorted(places),
            "start": first.strftime("%Y-%m-%dT%H:%M"),
            "end": last.strftime("%Y-%m-%dT%H:%M")}


@api_view(["POST"])
def find_routes(request):
    """Step 1: finds the truck routes and says which weather the browser must download."""
    form = TripRequest(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data

    try:
        origin = providers.geocode(data["origin"])
        destination = providers.geocode(data["destination"])
        found = providers.routes(origin, destination, data["departure"], data["load_lb"])
    except providers.ProviderError as error:
        return Response({"error": str(error)}, status=502)

    return Response({"routes": found,
                     "weather": weather_needed(build_routes(found, data), data["departure"])})


@api_view(["POST"])
def plan_trip(request):
    """Step 2: rates the routes from step 1 with the weather the browser downloaded."""
    form = WeatherRequest(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data

    routes = build_routes(data["routes"], data)
    try:
        providers.add_weather([c for route in routes for c in route["checkpoints"]],
                              data["forecasts"])
    except providers.ProviderError as error:
        return Response({"error": str(error)}, status=502)
    grid = heatmap.build(routes, data["departure"], data["load_lb"], data["forecasts"])

    # Work out the risk summary of each route
    for route in routes:
        route["summary"] = trip.summarize(route["checkpoints"], data["load_lb"], route["hours"])
        for checkpoint in route["checkpoints"]:
            checkpoint["level"] = checkpoint["level"].name  # send "LOW", not 0

    # Safest route first
    routes.sort(key=lambda route: trip.rank_key(route["summary"]))

    warnings = []
    if len(routes) < 3:
        warnings.append(f"The routing service returned only {len(routes)} route(s).")
    if routes[0]["summary"]["miles_by_level"]["NO_TRAVEL"] > 0:
        warnings.append("Every route has No Travel conditions. Delay the departure.")

    return Response({"routes": routes, "recommended": 0, "warnings": warnings, "heatmap": grid})
