"""Deterministic route, road-condition, and vehicle feasibility planning."""

from __future__ import annotations

import math
import sqlite3
from typing import Any


class LogisticsAgent:
    """Build delivery plans only when route, road, and capacity facts are known."""

    PASSABLE_CONDITIONS = {"open", "passable", "clear", "good", "normal"}
    BLOCKED_CONDITIONS = {"closed", "blocked", "impassable"}

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def plan(self, request: dict[str, Any]) -> dict[str, Any]:
        """Plan shipments using explicit routes and currently available vehicles.

        Expected input includes ``origin``, ``destination``, ``shipments`` (each
        with ``item``, ``quantity``, ``unit``, and ``weight_kg``), and ``routes``
        (each with endpoints, distance, travel time, and road condition).
        """
        if not isinstance(request, dict):
            return self._error("invalid_input", "Request must be a JSON object.")
        origin, destination = request.get("origin"), request.get("destination")
        shipments, routes = request.get("shipments"), request.get("routes")
        if not isinstance(origin, str) or not origin.strip() or not isinstance(destination, str) or not destination.strip():
            return self._error("insufficient_data", "Known origin and destination are required.")
        if not isinstance(shipments, list) or not shipments:
            return self._error("insufficient_data", "A non-empty shipments list is required.")
        if not isinstance(routes, list):
            return self._error("insufficient_data", "Route information must be provided as a list.")

        normalized_shipments: list[dict[str, Any]] = []
        for shipment in shipments:
            if not isinstance(shipment, dict):
                return self._error("invalid_input", "Each shipment must be an object.")
            item, unit, quantity, weight = (
                shipment.get("item"), shipment.get("unit"), shipment.get("quantity"), shipment.get("weight_kg")
            )
            if not isinstance(item, str) or not item.strip() or not isinstance(unit, str) or not unit.strip():
                return self._error("invalid_input", "Each shipment needs an item and unit.")
            if (
                isinstance(quantity, bool)
                or not isinstance(quantity, (int, float))
                or (isinstance(quantity, float) and not math.isfinite(quantity))
                or quantity < 0
            ):
                return self._error("invalid_input", "Shipment quantity must be finite and non-negative.")
            if weight is not None and (
                isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or (isinstance(weight, float) and not math.isfinite(weight))
                or weight < 0
            ):
                return self._error("invalid_input", "weight_kg must be finite and non-negative or null.")
            normalized_shipments.append(
                {"item": item.strip(), "unit": unit.strip(), "quantity": quantity, "weight_kg": weight}
            )

        selected_route = self._find_route(routes, origin, destination)
        if selected_route is None:
            route_result = {"status": "blocked", "reason": "route_information_missing"}
        elif self._has_matching_closure(request.get("known_road_closures", []), origin, destination):
            route_result = {"status": "blocked", "reason": "known_road_closure"}
        else:
            route_result = self._validate_route(selected_route)

        try:
            vehicle_rows = self.connection.execute(
                """SELECT vehicle_id, vehicle_type, capacity_kg, location
                         FROM vehicles
                         WHERE available = 1 AND current_assignment IS NULL
                         ORDER BY capacity_kg, vehicle_id"""
            ).fetchall()
        except sqlite3.Error as exc:
            return self._error("database_error", str(exc))

        vehicles = []
        for row in vehicle_rows:
            capacity = row[2]
            if (
                not isinstance(row[0], str)
                or not isinstance(row[1], str)
                or not isinstance(row[3], str)
                or isinstance(capacity, bool)
                or not isinstance(capacity, (int, float))
                or (isinstance(capacity, float) and not math.isfinite(capacity))
                or capacity < 0
            ):
                return self._error("database_error", "Vehicle inventory contains an invalid row.")
            vehicles.append(
                {
                    "vehicle_id": row[0],
                    "vehicle_type": row[1],
                    "capacity_kg": capacity,
                    "location": row[3],
                }
            )
        used_vehicle_ids: set[str] = set()
        deliveries: list[dict[str, Any]] = []
        for shipment in normalized_shipments:
            entry: dict[str, Any] = {
                **shipment,
                "origin": origin,
                "destination": destination,
                "delivery_status": "not_dispatched",
            }
            if shipment["weight_kg"] is None:
                entry.update({"status": "blocked", "reason": "shipment_weight_unknown"})
            elif route_result["status"] != "feasible":
                entry.update({"status": "blocked", "reason": route_result["reason"]})
            else:
                vehicle = next(
                    (
                        candidate
                        for candidate in vehicles
                        if candidate["vehicle_id"] not in used_vehicle_ids
                        and candidate["location"].strip().casefold() == origin.strip().casefold()
                        and candidate["capacity_kg"] >= shipment["weight_kg"]
                    ),
                    None,
                )
                if vehicle is None:
                    at_origin = [
                        candidate for candidate in vehicles
                        if candidate["location"].strip().casefold() == origin.strip().casefold()
                        and candidate["vehicle_id"] not in used_vehicle_ids
                    ]
                    reason = "no_available_vehicle" if not at_origin else "vehicle_capacity_insufficient"
                    entry.update({"status": "blocked", "reason": reason})
                else:
                    used_vehicle_ids.add(vehicle["vehicle_id"])
                    entry.update(
                        {
                            "status": "planned",
                            "vehicle": vehicle,
                            "route": route_result["route"],
                            "delivery_status": "not_dispatched",
                        }
                    )
            deliveries.append(entry)

        planned_count = sum(delivery["status"] == "planned" for delivery in deliveries)
        status = "planned" if planned_count == len(deliveries) else (
            "partially_planned" if planned_count else "unable_to_plan"
        )
        return {
            "status": status,
            "incident_id": request.get("incident_id"),
            "deliveries": deliveries,
            "planned_count": planned_count,
            "blocked_count": len(deliveries) - planned_count,
            "dispatch_status": "not_dispatched",
        }

    @classmethod
    def _find_route(
        cls, routes: list[Any], origin: str, destination: str
    ) -> dict[str, Any] | None:
        for route in routes:
            if not isinstance(route, dict):
                continue
            route_origin, route_destination = route.get("origin"), route.get("destination")
            if (
                isinstance(route_origin, str)
                and isinstance(route_destination, str)
                and route_origin.strip().casefold() == origin.strip().casefold()
                and route_destination.strip().casefold() == destination.strip().casefold()
            ):
                return route
        return None

    @classmethod
    def _validate_route(cls, route: dict[str, Any]) -> dict[str, Any]:
        condition = route.get("road_condition")
        verification = route.get("road_verification_status")
        if verification != "operator_verified":
            return {"status": "blocked", "reason": "road_condition_unverified"}
        if not isinstance(condition, str) or not condition.strip():
            return {"status": "blocked", "reason": "road_condition_unknown"}
        normalized_condition = condition.strip().casefold()
        if normalized_condition in cls.BLOCKED_CONDITIONS:
            return {"status": "blocked", "reason": "road_closed"}
        if normalized_condition not in cls.PASSABLE_CONDITIONS:
            return {"status": "blocked", "reason": "road_condition_unknown"}

        distance = route.get("distance_km")
        travel_time = route.get("travel_time_minutes")
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or (isinstance(value, float) and not math.isfinite(value))
            or value < 0
            for value in (distance, travel_time)
        ):
            return {"status": "blocked", "reason": "route_metrics_unknown"}
        return {
            "status": "feasible",
            "route": {
                "origin": route["origin"],
                "destination": route["destination"],
                "distance_km": distance,
                "travel_time_minutes": travel_time,
                "road_condition": condition,
                "source": route.get("source"),
            },
        }

    @staticmethod
    def _has_matching_closure(closures: Any, origin: str, destination: str) -> bool:
        if not isinstance(closures, list):
            return False
        for closure in closures:
            if not isinstance(closure, dict) or closure.get("active", True) is False:
                continue
            closure_origin = closure.get("origin")
            closure_destination = closure.get("destination")
            if (
                isinstance(closure_destination, str)
                and closure_destination.strip().casefold() == destination.strip().casefold()
                and (
                    closure_origin is None
                    or not isinstance(closure_origin, str)
                    or closure_origin.strip().casefold() == origin.strip().casefold()
                )
            ):
                return True
        return False

    @staticmethod
    def _error(code: str, message: str) -> dict[str, Any]:
        return {"status": "error", "error": {"code": code, "message": message}}
