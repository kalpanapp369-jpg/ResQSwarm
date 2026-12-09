"""Current weather observations from the public Open-Meteo API."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class WeatherService:
    """Fetch weather observations; unavailable responses remain explicitly unknown."""

    WEATHER_CODES = {
        0: "Clear sky",
        1: "Mainly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Fog",
        48: "Depositing rime fog",
        51: "Light drizzle",
        53: "Moderate drizzle",
        55: "Dense drizzle",
        61: "Slight rain",
        63: "Moderate rain",
        65: "Heavy rain",
        71: "Slight snow",
        73: "Moderate snow",
        75: "Heavy snow",
        80: "Rain showers",
        81: "Moderate rain showers",
        82: "Violent rain showers",
        95: "Thunderstorm",
        96: "Thunderstorm with hail",
        99: "Thunderstorm with heavy hail",
    }

    def __init__(self, timeout_seconds: float = 6.0) -> None:
        self.timeout_seconds = timeout_seconds

    def get_current_conditions(self, latitude: float, longitude: float) -> dict[str, Any]:
        """Return current Open-Meteo observations for explicit coordinates."""
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            return self._unknown("invalid_coordinates", "Latitude or longitude is out of range.")
        query = urlencode(
            {
                "latitude": latitude,
                "longitude": longitude,
                "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,weather_code",
                "timezone": "UTC",
            }
        )
        request = Request(
            f"https://api.open-meteo.com/v1/forecast?{query}",
            headers={"User-Agent": "ResQSwarm/0.1 (emergency coordination demo)"},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
            current = payload.get("current") if isinstance(payload, dict) else None
            if not isinstance(current, dict):
                return self._unknown("invalid_weather_response", "Weather response has no current observation.")
            code = current.get("weather_code")
            return {
                "status": "available",
                "conditions": {
                    "temperature_c": current.get("temperature_2m"),
                    "relative_humidity_percent": current.get("relative_humidity_2m"),
                    "precipitation_mm": current.get("precipitation"),
                    "wind_speed_kmh": current.get("wind_speed_10m"),
                    "weather_code": code,
                    "description": self.WEATHER_CODES.get(code, "Unmapped weather code"),
                },
                "observed_at": current.get("time"),
                "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "coordinates": {"latitude": latitude, "longitude": longitude},
                "source": "Open-Meteo",
                "road_safety_assessment": "not_provided_by_weather_service",
            }
        except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            return self._unknown("weather_service_unavailable", str(exc))

    @staticmethod
    def _unknown(code: str, message: str) -> dict[str, Any]:
        return {
            "status": "unknown",
            "conditions": None,
            "source": None,
            "error": {"code": code, "message": message},
        }
