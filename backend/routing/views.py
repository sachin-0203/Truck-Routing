from datetime import timedelta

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


def plan_routes(data):
    """Gets the routes, adds weather to their checkpoints and builds the heatmap."""
    origin = providers.geocode(data["origin"])
    destination = providers.geocode(data["destination"])
    found = providers.routes(origin, destination, data["departure"], data["load_lb"])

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

    all_checkpoints = []
    for route in routes:
        all_checkpoints.extend(route["checkpoints"])
    providers.add_weather(all_checkpoints)

    grid = heatmap.build(routes, data["departure"], data["load_lb"])
    return routes, grid


@api_view(["POST"])
def plan_trip(request):
    form = TripRequest(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data

    try:
        routes, grid = plan_routes(data)
    except providers.ProviderError as error:
        return Response({"error": str(error)}, status=502)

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
