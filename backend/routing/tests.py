from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import SimpleTestCase

from . import heatmap, providers, trip
from .risk import Level, classify, rain_level, snow_level, wind_level

NOW = datetime.now(timezone.utc)


def hourly(wind):
    start = int(NOW.timestamp())
    return {"time": [start + 3600 * i for i in range(100)], "wind_speed_10m": [wind] * 100,
            "rain": [0] * 100, "showers": [0] * 100, "snowfall": [0] * 100}


class Everywhere(dict):
    """Forecasts with the same weather at every place."""
    def __init__(self, wind):
        super().__init__()
        self.hourly = hourly(wind)

    def get(self, key, default=None):
        return self.hourly


class HeatmapTests(SimpleTestCase):
    def test_grid_has_49_hours_per_cell(self):
        route = {"path": [(35.1, -100), (35.1, -99)], "miles": 57, "departure": NOW}
        grid = heatmap.build([route], NOW, 1000, Everywhere(30))
        self.assertGreater(len(grid["cells"]), 9)
        self.assertEqual(grid["cells"][0]["levels"], [1] * 49)


class RiskTests(SimpleTestCase):
    def test_wind_bands(self):
        for mph, level in [(24.9, 0), (25, 1), (35, 2), (45, 3), (54.9, 3), (55, 4)]:
            self.assertEqual(wind_level(mph, 0), level, mph)

    def test_load_rules(self):
        self.assertEqual(wind_level(45, 30_000), Level.SEVERE)
        self.assertEqual(wind_level(45, 30_001), Level.NO_TRAVEL)
        self.assertEqual(wind_level(35, 40_000), Level.HIGH)
        self.assertEqual(wind_level(35, 40_001), Level.SEVERE)

    def test_precipitation_boundaries(self):
        for rate, level in [(0.09, 0), (0.10, 1), (0.25, 2), (0.50, 3), (1.00, 3), (1.01, 4)]:
            self.assertEqual(rain_level(rate), level, rate)
        for rate, level in [(0.4, 0), (0.5, 1), (1.0, 2), (2.0, 3), (3.0, 3), (3.1, 4)]:
            self.assertEqual(snow_level(rate), level, rate)

    def test_worst_condition_wins(self):
        self.assertEqual(classify(10, 0.6, 0, 0), Level.SEVERE)


class TripTests(SimpleTestCase):
    def test_checkpoints_and_etas(self):
        cps = trip.checkpoints([(35, -100), (35, -99), (35, -98)], 100, 2, NOW, 25)
        self.assertEqual([c["mile"] for c in cps], [0, 25, 50, 75, 100])
        self.assertEqual(cps[2]["eta"], NOW + timedelta(hours=1))

    def test_ranking_prefers_safety_over_speed(self):
        def summary(no_travel, severe, high, avg, hours):
            return {"miles_by_level": {"NO_TRAVEL": no_travel, "SEVERE": severe, "HIGH": high},
                    "average_risk": avg, "duration_hours": hours}
        safe, fast, blocked = summary(0, 0, 50, 1, 12), summary(0, 10, 0, 0.1, 8), summary(5, 0, 0, 0, 5)
        self.assertEqual(sorted([blocked, fast, safe], key=trip.rank_key), [safe, fast, blocked])


FOUND = [{"points": [[lat, -100], [lat, -99]], "miles": 60, "hours": h}
         for lat, h in [(35, 1), (37, 2)]]


class ApiTests(SimpleTestCase):
    def post(self, path="/api/trips/", **extra):
        body = {"origin": "A", "destination": "B", "load_lb": 42000,
                "departure": (NOW + timedelta(hours=2)).isoformat(), **extra}
        return self.client.post(path, body, content_type="application/json")

    def test_step_one_lists_the_weather_to_download(self):
        with patch.object(providers, "geocode", return_value=(35, -100)), \
             patch.object(providers, "routes", return_value=FOUND):
            data = self.post("/api/routes/").json()
        self.assertEqual(len(data["routes"]), 2)
        self.assertIn("35.00,-100.00", data["weather"]["places"])
        self.assertIn("37.00,-99.00", data["weather"]["places"])
        self.assertLess(data["weather"]["start"], data["weather"]["end"])

    def test_recommends_calmest_route(self):
        # Windy on the southern route (latitude 35), calm on the northern one (37)
        forecasts = {}
        with patch.object(providers, "geocode", return_value=(35, -100)), \
             patch.object(providers, "routes", return_value=FOUND):
            for place in self.post("/api/routes/").json()["weather"]["places"]:
                forecasts[place] = hourly(40 if place.startswith("35.") else 5)
        data = self.post(routes=FOUND, forecasts=forecasts).json()
        self.assertEqual(data["routes"][0]["summary"]["worst_level"], "LOW")
        self.assertEqual(data["routes"][1]["summary"]["worst_level"], "SEVERE")

    def test_missing_weather_is_reported(self):
        response = self.post(routes=FOUND, forecasts={})
        self.assertEqual(response.status_code, 502)
        self.assertIn("Weather data is missing", response.json()["error"])

    def test_rejects_bad_weather_data(self):
        response = self.post(routes=FOUND, forecasts={"35.00,-100.00": {"time": "x"}})
        self.assertEqual(response.status_code, 400)

    def test_rejects_past_departure(self):
        self.assertEqual(self.post(departure="2020-01-01T00:00:00Z").status_code, 400)


class RoutingProviderTests(SimpleTestCase):
    def test_parses_tomtom_response(self):
        data = {"routes": [{"summary": {"lengthInMeters": 160934.4, "travelTimeInSeconds": 7200},
                            "legs": [{"points": [{"latitude": 1, "longitude": 2}]}]}]}
        with patch.dict("os.environ", {"TOMTOM_API_KEY": "x"}), \
             patch.object(providers, "_get", return_value=data):
            route = providers.routes((1, 2), (3, 4), NOW, 1000)[0]
        self.assertEqual((route["points"], round(route["miles"]), route["hours"]), ([(1, 2)], 100, 2))