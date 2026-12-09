"""OpenStreetMap geocoding and OSRM route estimates with explicit caveats."""

from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


class RouteService:
    """Fetch route geometry metrics; never infer that roads are safe or open."""

    def __init__(self, timeout_seconds: float = 6.0) -> None:
        self.timeout_seconds = timeout_seconds

    def geocode(self, location: str) -> dict[str, Any]:
        """Resolve a place name through OpenStreetMap Nominatim."""
        if not isinstance(location, str) or not location.strip():
            return self._error("invalid_location", "A non-empty location is required.")
        url = (
            "https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&q="
            + quote(location.strip())
        )
        try:
            payload = self._get_json(url)
            if not isinstance(payload, list) or not payload:
                return self._error("location_not_found", f"No OSM result for {location.strip()}.")
            result = payload[0]
            return {
                "status": "available",
                "query": location.strip(),
                "latitude": float(result["lat"]),
                "longitude": float(result["lon"]),
                "display_name": result.get("display_name"),
                "source": "OpenStreetMap Nominatim",
            }
        except (KeyError, TypeError, ValueError) as exc:
            return self._error("invalid_geocoding_response", str(exc))
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            return self._error("geocoding_unavailable", str(exc))

    def get_route(self, origin: str, destination: str) -> dict[str, Any]:
        """Return OSRM route alternatives with road condition left unverified."""
        origin_result = self.geocode(origin)
        if origin_result.get("status") != "available":
            return {"status": "unavailable", "error": origin_result["error"], "routes": []}
        destination_result = self.geocode(destination)
        if destination_result.get("status") != "available":
            return {"status": "unavailable", "error": destination_result["error"], "routes": []}

        coordinates = (
            f"{origin_result['longitude']},{origin_result['latitude']};"
            f"{destination_result['longitude']},{destination_result['latitude']}"
        )
        url = f"https://router.project-osrm.org/route/v1/driving/{coordinates}?overview=false&alternatives=true&steps=false"
        try:
            payload = self._get_json(url)
            if not isinstance(payload, dict) or payload.get("code") != "Ok":
                message = payload.get("message", "No route found.") if isinstance(payload, dict) else "Invalid route response."
                return self._error("route_not_found", str(message), routes=[])
            routes = [
                {
                    "origin": origin.strip(),
                    "destination": destination.strip(),
                    "distance_km": round(float(route["distance"]) / 1000, 2),
                    "travel_time_minutes": round(float(route["duration"]) / 60, 1),
                    "road_condition": "unknown",
                    "road_verification_status": "unverified",
                    "source": "OSRM public routing service",
                    "geometry": route.get("geometry"),
                }
                for route in payload.get("routes", [])
            ]
            return {
                "status": "available" if routes else "unavailable",
                "routes": routes,
                "warning": "Distance and time are routing estimates; road closures and safety are unverified.",
                "source": "OpenStreetMap / OSRM",
            }
        except (KeyError, TypeError, ValueError) as exc:
            return self._error("invalid_route_response", str(exc), routes=[])
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            return self._error("routing_unavailable", str(exc), routes=[])

    def _get_json(self, url: str) -> Any:
        request = Request(url, headers={"User-Agent": "ResQSwarm/0.1 (emergency coordination demo)"})
        with urlopen(request, timeout=self.timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))

    @staticmethod
    def _error(code: str, message: str, **details: Any) -> dict[str, Any]:
        return {"status": "error", "error": {"code": code, "message": message}, **details}
