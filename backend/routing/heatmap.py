"""Builds the heatmap: a risk level for every map square, for every hour from 0 to 48."""
from datetime import timedelta
from math import floor

from . import providers, trip
from .risk import classify

SQUARE_SIZE = 0.5  # degrees, roughly 35 miles
LAST_HOUR = 48
NO_FORECAST = -1


def find_squares(routes):
    """Returns the centre of every square on or next to a route."""
    squares = set()  # a set, so a square shared by two routes is stored once

    for route in routes:
        # Take a point every 20 miles. Travel time is not needed here, so it is 0.
        points = trip.checkpoints(route["path"], route["miles"], 0, route["departure"], 20)

        for point in points:
            row = floor(point["lat"] / SQUARE_SIZE)
            column = floor(point["lon"] / SQUARE_SIZE)

            # Add this square and the 8 squares around it
            for row_step in (-1, 0, 1):
                for column_step in (-1, 0, 1):
                    squares.add((row + row_step, column + column_step))

    centres = []
    for row, column in sorted(squares):
        latitude = (row + 0.5) * SQUARE_SIZE
        longitude = (column + 0.5) * SQUARE_SIZE
        centres.append((latitude, longitude))
    return centres


def hourly_levels(forecast, departure, load_lb):
    """Returns 49 risk levels for one square."""
    levels = []
    for hour in range(LAST_HOUR + 1):
        weather = providers.weather_at(forecast, departure + timedelta(hours=hour))

        if weather is None:
            levels.append(NO_FORECAST)
        else:
            wind, rain, snow = weather
            levels.append(int(classify(wind, rain, snow, load_lb)))
    return levels


def build(routes, departure, load_lb, forecasts):
    """`forecasts` maps providers.weather_key() to Open-Meteo's hourly data."""
    cells = []
    for latitude, longitude in find_squares(routes):
        forecast = forecasts.get(providers.weather_key(latitude, longitude))
        if forecast is None:
            levels = [NO_FORECAST] * (LAST_HOUR + 1)
        else:
            levels = hourly_levels(forecast, departure, load_lb)
        cells.append({"lat": latitude, "lon": longitude, "levels": levels})
    return {"cell": SQUARE_SIZE, "cells": cells}
