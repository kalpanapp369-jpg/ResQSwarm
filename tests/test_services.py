"""Offline tests for Open-Meteo and OSM/OSRM service boundaries."""

import json
import unittest
from unittest.mock import patch
from urllib.error import URLError

from services.route_service import RouteService
from services.weather_service import WeatherService


class FakeResponse:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.value).encode("utf-8")


class ExternalServiceTests(unittest.TestCase):
    def test_weather_observations_parse_without_claiming_road_safety(self):
        payload = {
            "current": {
                "temperature_2m": 8.5,
                "relative_humidity_2m": 91,
                "precipitation": 3.2,
                "wind_speed_10m": 22,
                "weather_code": 65,
                "time": "2026-12-09T12:00",
            }
        }
        with patch("services.weather_service.urlopen", return_value=FakeResponse(payload)):
            result = WeatherService().get_current_conditions(45, -73)

        self.assertEqual(result["status"], "available")
        self.assertEqual(result["conditions"]["description"], "Heavy rain")
        self.assertEqual(result["source"], "Open-Meteo")
        self.assertEqual(result["road_safety_assessment"], "not_provided_by_weather_service")

    def test_weather_timeout_is_unknown_not_a_fabricated_forecast(self):
        with patch("services.weather_service.urlopen", side_effect=URLError("offline")):
            result = WeatherService(timeout_seconds=0.01).get_current_conditions(45, -73)

        self.assertEqual(result["status"], "unknown")
        self.assertIsNone(result["conditions"])
        self.assertEqual(result["error"]["code"], "weather_service_unavailable")

    def test_osrm_metrics_keep_road_condition_unverified(self):
        service = RouteService()
        locations = iter(
            [
                {"status": "available", "latitude": 1, "longitude": 2},
                {"status": "available", "latitude": 3, "longitude": 4},
            ]
        )
        service.geocode = lambda location: next(locations)
        service._get_json = lambda url: {
            "code": "Ok",
            "routes": [{"distance": 12500, "duration": 2400, "geometry": "encoded"}],
        }

        result = service.get_route("Origin", "Destination")
        route = result["routes"][0]

        self.assertEqual(result["status"], "available")
        self.assertEqual(route["distance_km"], 12.5)
        self.assertEqual(route["travel_time_minutes"], 40)
        self.assertEqual(route["road_condition"], "unknown")
        self.assertEqual(route["road_verification_status"], "unverified")

    def test_geocoding_timeout_returns_structured_error(self):
        with patch("services.route_service.urlopen", side_effect=URLError("offline")):
            result = RouteService(timeout_seconds=0.01).geocode("Somewhere")

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"]["code"], "geocoding_unavailable")


if __name__ == "__main__":
    unittest.main()
