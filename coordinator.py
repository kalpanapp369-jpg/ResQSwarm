"""Coordinate the emergency, supply, and logistics agents."""

import math
import os
import re
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from agents.emergency_agent import EmergencyAgent
from agents.logistics_agent import LogisticsAgent
from agents.supply_agent import SupplyAgent
from database import (
    initialize_database,
    initialize_schema,
    log_agent_execution,
    release_inventory_reservations,
    write_system_log,
)
from services.route_service import RouteService
from services.weather_service import WeatherService


class ResponseCoordinator:
    """Orchestrate an emergency assessment into a human-gated relief plan."""

    def __init__(
        self,
        connection: sqlite3.Connection | None = None,
        emergency_agent: EmergencyAgent | None = None,
        supply_agent: SupplyAgent | None = None,
        logistics_agent: LogisticsAgent | None = None,
    ) -> None:
        self.connection = connection if connection is not None else initialize_database()
        initialize_schema(self.connection)
        self.emergency_agent = emergency_agent if emergency_agent is not None else EmergencyAgent()
        self.supply_agent = supply_agent if supply_agent is not None else SupplyAgent(self.connection)
        self.logistics_agent = logistics_agent if logistics_agent is not None else LogisticsAgent(self.connection)
        self.weather_service = WeatherService()
        self.route_service = RouteService()
        self.workflow_status = "idle"
        self.run_id: str | None = None
        self.execution_callback: Any | None = None

    def coordinate_response(
        self,
        emergency_report: dict[str, Any],
        logistics_context: dict[str, Any] | None = None,
        human_approval: dict[str, Any] | None = None,
        execution_callback: Any | None = None,
    ) -> dict[str, Any]:
        """Run assessment, allocation, and planning without dispatching anything.

        ``logistics_context`` may provide ``origin``, ``destination``, ``routes``,
        and ``weight_per_unit_kg`` keyed by ``"item|unit"`` (or item name).
        Each weight is a known per-unit weight, never a coordinator estimate.
        Human approval is recorded only when both ``approved`` and ``approved_by``
        are provided; approval does not dispatch the plan.
        """
        self.workflow_status = "in_progress"
        self.run_id = uuid.uuid4().hex
        self.execution_callback = execution_callback
        context = logistics_context if isinstance(logistics_context, dict) else {}
        execution: list[dict[str, Any]] = []
        for agent_name in ("emergency", "supply", "logistics"):
            self._notify_execution({"agent": agent_name, "status": "waiting"})

        emergency_result = self._run_agent(
            "emergency_analysis", self.emergency_agent.analyze, emergency_report
        )
        execution.append(self._execution_record("emergency", emergency_result))
        if emergency_result.get("status") != "analyzed":
            self.workflow_status = "blocked"
            return self._consolidate(
                emergency_report, emergency_result, None, None, context, human_approval, execution
            )

        supply_request = {
            "incident_id": emergency_result.get("incident_id"),
            "requirements": emergency_result.get("estimated_supplies", []),
            "emergency_analysis": emergency_result,
        }
        supply_result = self._run_agent("supply_allocation", self.supply_agent.allocate, supply_request)
        execution.append(self._execution_record("supply", supply_result))
        if supply_result.get("status") == "error":
            self.workflow_status = "blocked"
            return self._consolidate(
                emergency_report, emergency_result, supply_result, None, context, human_approval, execution
            )

        allocations = supply_result.get("allocations", [])
        invalid_allocation = not isinstance(allocations, list) or any(
            not isinstance(item, dict)
            or not isinstance(item.get("item"), str)
            or not item["item"].strip()
            or not isinstance(item.get("unit"), str)
            or not item["unit"].strip()
            or isinstance(item.get("quantity"), bool)
            or not isinstance(item.get("quantity"), (int, float))
            or (isinstance(item.get("quantity"), float) and not math.isfinite(item["quantity"]))
            or item["quantity"] < 0
            or (
                item.get("supplier_location") is not None
                and not isinstance(item.get("supplier_location"), str)
            )
            for item in allocations
        )
        if invalid_allocation:
            supply_result = self._agent_error(
                "invalid_agent_output", "Supply agent allocations must be a list of objects."
            )
            execution.append(self._execution_record("coordinator", supply_result))
            self.workflow_status = "blocked"
            return self._consolidate(
                emergency_report, emergency_result, supply_result, None, context, human_approval, execution
            )

        if allocations:
            logistics_result = self._plan_allocations(
                emergency_result, supply_result, allocations, context, execution
            )
        else:
            logistics_result = {
                "status": "skipped",
                "reason": "no_allocated_supplies",
                "deliveries": [],
                "planned_count": 0,
                "blocked_count": 0,
                "dispatch_status": "not_dispatched",
            }
            execution.append({"agent": "logistics", "status": "skipped", "result": logistics_result})

        has_shortages = bool(supply_result.get("shortages"))
        has_blockers = logistics_result.get("blocked_count", 0) > 0 or logistics_result.get("status") in {
            "error", "unable_to_plan"
        }
        if logistics_result.get("planned_count", 0) == 0:
            self.workflow_status = "blocked"
        elif has_shortages or has_blockers:
            self.workflow_status = "partially_completed"
        else:
            self.workflow_status = "completed"

        return self._consolidate(
            emergency_report,
            emergency_result,
            supply_result,
            logistics_result,
            context,
            human_approval,
            execution,
        )

    def _plan_allocations(
        self,
        emergency_result: dict[str, Any],
        supply_result: dict[str, Any],
        allocations: list[dict[str, Any]],
        context: dict[str, Any],
        execution: list[dict[str, Any]],
    ) -> dict[str, Any]:
        grouped: dict[str | None, list[dict[str, Any]]] = {}
        fallback_origin = context.get("origin")
        for allocation in allocations:
            supplier_location = allocation.get("supplier_location")
            origin = supplier_location if isinstance(supplier_location, str) and supplier_location.strip() else fallback_origin
            if not isinstance(origin, str) or not origin.strip():
                origin = None
            shipment = dict(allocation)
            shipment["weight_kg"] = self._known_weight(allocation, context.get("weight_per_unit_kg"))
            grouped.setdefault(origin, []).append(shipment)

        results: list[dict[str, Any]] = []
        for origin, shipments in grouped.items():
            request = {
                "incident_id": emergency_result.get("incident_id"),
                "origin": origin,
                "destination": context.get("destination"),
                "shipments": shipments,
                "routes": context.get("routes", []),
                "known_road_closures": context.get("known_road_closures", []),
                "weather_information": context.get("weather_information"),
                "emergency_analysis": emergency_result,
                "supply_allocation": supply_result,
            }
            result = self._run_agent("logistics_plan", self.logistics_agent.plan, request)
            if result.get("status") != "error":
                deliveries = result.get("deliveries")
                valid_deliveries = isinstance(deliveries, list) and all(
                    isinstance(delivery, dict)
                    and delivery.get("status") in {"planned", "blocked"}
                    and (
                        delivery.get("status") != "planned"
                        or (
                            isinstance(delivery.get("vehicle"), dict)
                            and isinstance(delivery.get("route"), dict)
                        )
                    )
                    for delivery in deliveries
                )
                if not valid_deliveries:
                    result = self._agent_error(
                        "invalid_agent_output", "Logistics agent returned an invalid delivery plan."
                    )
                else:
                    result = {
                        **result,
                        "deliveries": [
                            {**delivery, "delivery_status": "not_dispatched"}
                            for delivery in deliveries
                        ],
                        "dispatch_status": "not_dispatched",
                    }
            execution.append(self._execution_record("logistics", result, origin=origin))
            results.append(result)

        deliveries = [
            delivery
            for result in results
            for delivery in result.get("deliveries", [])
            if isinstance(delivery, dict)
        ]
        planned_count = sum(delivery.get("status") == "planned" for delivery in deliveries)
        blocked_count = sum(delivery.get("status") == "blocked" for delivery in deliveries)
        errors = [result for result in results if result.get("status") == "error"]
        if planned_count == 0:
            status = "unable_to_plan"
        elif blocked_count or errors:
            status = "partially_planned"
        else:
            status = "planned"
        return {
            "status": status,
            "deliveries": deliveries,
            "planning_errors": errors,
            "planned_count": planned_count,
            "blocked_count": blocked_count + len(errors),
            "dispatch_status": "not_dispatched",
        }

    @staticmethod
    def _known_weight(allocation: dict[str, Any], weights: Any) -> float | int | None:
        if not isinstance(weights, dict):
            return None
        item, unit, quantity = allocation.get("item"), allocation.get("unit"), allocation.get("quantity")
        rate = weights.get(f"{item}|{unit}", weights.get(item))
        if (
            isinstance(quantity, bool)
            or not isinstance(quantity, (int, float))
            or (isinstance(quantity, float) and not math.isfinite(quantity))
            or quantity < 0
            or isinstance(rate, bool)
            or not isinstance(rate, (int, float))
            or (isinstance(rate, float) and not math.isfinite(rate))
            or rate < 0
        ):
            return None
        return quantity * rate

    def _run_agent(self, name: str, agent_method: Any, agent_input: Any) -> dict[str, Any]:
        started_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        start_time = time.perf_counter()
        self._notify_execution({"agent": name, "status": "running", "input": agent_input})
        try:
            result = agent_method(agent_input)
        except Exception as exc:
            result = self._agent_error(f"{name}_failed", self._redact_secret(str(exc)))
        if not isinstance(result, dict):
            result = self._agent_error(
                "invalid_agent_output", f"{name} must return a JSON object."
            )
        completed_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        self._last_execution_record = {
            "agent": name,
            "status": "failed" if result.get("status") == "error" else "completed",
            "decision": result.get("status"),
            "details": {},
            "input": agent_input,
            "result": result,
            "started_at": started_at,
            "completed_at": completed_at,
            "duration_ms": round((time.perf_counter() - start_time) * 1000, 3),
        }
        self._notify_execution(
            {
                "agent": name,
                "status": "failed" if result.get("status") == "error" else "completed",
                "input": agent_input,
                "output": result,
                "duration_ms": self._last_execution_record["duration_ms"],
            }
        )
        return result

    def _notify_execution(self, event: dict[str, Any]) -> None:
        if self.execution_callback is None:
            return
        aliases = {
            "emergency_analysis": "emergency",
            "supply_allocation": "supply",
            "logistics_plan": "logistics",
        }
        normalized_event = {**event, "agent": aliases.get(event.get("agent"), event.get("agent"))}
        try:
            self.execution_callback(normalized_event)
        except Exception:
            return

    def _execution_record(self, agent: str, result: dict[str, Any], **details: Any) -> dict[str, Any]:
        record = getattr(self, "_last_execution_record", None)
        if record is None:
            timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            record = {
                "input": {},
                "started_at": timestamp,
                "completed_at": timestamp,
                "duration_ms": 0,
            }
        self._last_execution_record = None
        return {
            **record,
            "agent": agent,
            "status": "failed" if result.get("status") == "error" else "completed",
            "decision": result.get("status"),
            "details": details,
            "result": result,
        }

    def _consolidate(
        self,
        emergency_report: Any,
        emergency_result: dict[str, Any],
        supply_result: dict[str, Any] | None,
        logistics_result: dict[str, Any] | None,
        context: dict[str, Any],
        human_approval: dict[str, Any] | None,
        execution: list[dict[str, Any]],
    ) -> dict[str, Any]:
        deliveries = logistics_result.get("deliveries", []) if logistics_result else []
        planned = [
            item for item in deliveries
            if isinstance(item, dict) and item.get("status") == "planned"
        ]
        shortages = supply_result.get("shortages", []) if supply_result else []
        allocation_rows = supply_result.get("allocations", []) if supply_result else []
        plan_feasible = bool(
            logistics_result
            and logistics_result.get("planned_count", 0) > 0
            and logistics_result.get("planned_count") == len(allocation_rows)
            and not shortages
            and supply_result
            and supply_result.get("status") == "allocated"
            and not logistics_result.get("planning_errors")
        )
        if allocation_rows and not plan_feasible:
            try:
                released_count = release_inventory_reservations(self.connection, allocation_rows)
                supply_result["reservation_status"] = "released_infeasible_plan"
                supply_result["released_reservation_count"] = released_count
                if logistics_result is not None:
                    logistics_result["deliveries"] = [
                        {
                            key: value
                            for key, value in delivery.items()
                            if key != "vehicle"
                        }
                        | {
                            "status": "blocked",
                            "reason": "plan_not_fully_feasible"
                            if delivery.get("status") == "planned"
                            else delivery.get("reason", "plan_not_fully_feasible"),
                            "delivery_status": "not_dispatched",
                        }
                        for delivery in logistics_result.get("deliveries", [])
                    ]
                    logistics_result["planned_count"] = 0
                    logistics_result["blocked_count"] = len(logistics_result["deliveries"])
                    logistics_result["status"] = "unable_to_plan"
                    logistics_result["dispatch_status"] = "not_dispatched"
                self.workflow_status = "blocked"
            except (sqlite3.Error, ValueError) as exc:
                self.workflow_status = "blocked"
                try:
                    write_system_log(self.connection, "error", "coordinator", f"Could not release stock reservations: {exc}")
                except sqlite3.Error:
                    pass
        elif plan_feasible and supply_result is not None:
            supply_result["reservation_status"] = "reserved_pending_approval"

        planned = [
            item for item in (logistics_result.get("deliveries", []) if logistics_result else [])
            if isinstance(item, dict) and item.get("status") == "planned"
        ]
        approval_is_valid = (
            isinstance(human_approval, dict)
            and human_approval.get("approved") is True
            and isinstance(human_approval.get("approved_by"), str)
            and bool(human_approval["approved_by"].strip())
        )
        if approval_is_valid:
            approval_status = "approved"
        elif human_approval is None:
            approval_status = "pending"
        else:
            approval_status = "not_approved"

        if planned:
            order_status = "approved_not_dispatched" if approval_is_valid else "awaiting_human_approval"
        elif supply_result and supply_result.get("status") != "error":
            order_status = "blocked_or_unfulfilled"
        else:
            order_status = "not_created"

        consolidated = {
            "workflow_status": self.workflow_status,
            "run_id": self.run_id,
            "plan_feasible": plan_feasible,
            "weather_information": context.get("weather_information")
            if isinstance(context.get("weather_information"), dict)
            else {"status": "unknown", "conditions": None, "source": None},
            "emergency_details": {
                "report": emergency_report,
                "analysis": emergency_result,
            },
            "supply_allocation": supply_result,
            "shortages": shortages,
            "logistics_plan": logistics_result,
            "vehicle_assignment": [item.get("vehicle") for item in planned],
            "route_information": context.get("routes", []),
            "order_status": {
                "status": order_status,
                "human_approval_required": True,
                "human_approval_status": approval_status,
                "dispatch_status": "not_dispatched",
            },
            "agent_execution": execution,
        }
        self._persist_execution(execution, emergency_result.get("incident_id"))
        consolidated["workflow_status"] = self.workflow_status
        return consolidated

    def _persist_execution(self, execution: list[dict[str, Any]], incident_code: Any) -> None:
        if self.run_id is None:
            return
        safe_incident_code = incident_code if isinstance(incident_code, str) else None
        for sequence, record in enumerate(execution, start=1):
            try:
                log_agent_execution(self.connection, self.run_id, safe_incident_code, sequence, record)
                if record.get("status") == "failed":
                    error = record.get("result", {}).get("error", {})
                    message = error.get("message", "Agent failed.") if isinstance(error, dict) else "Agent failed."
                    write_system_log(
                        self.connection,
                        "error",
                        str(record.get("agent", "agent")),
                        str(message),
                        safe_incident_code,
                    )
            except (sqlite3.Error, TypeError, ValueError):
                self.workflow_status = "blocked"

    @staticmethod
    def _agent_error(code: str, message: str) -> dict[str, Any]:
        return {"status": "error", "error": {"code": code, "message": message}}

    @staticmethod
    def _redact_secret(message: str) -> str:
        api_key = os.getenv("GEMINI_API_KEY")
        if api_key:
            message = message.replace(api_key, "[redacted]")
        return re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[redacted]", message)[:1000]
