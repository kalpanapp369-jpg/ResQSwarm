"""End-to-end orchestration tests using deterministic fake agents."""

import json
import sqlite3
import unittest

from coordinator import ResponseCoordinator


class FakeEmergencyAgent:
    def __init__(self, result):
        self.result = result
        self.received_report = None

    def analyze(self, report):
        self.received_report = report
        return self.result


class FakeSupplyAgent:
    def __init__(self, result):
        self.result = result
        self.received_request = None

    def allocate(self, request):
        self.received_request = request
        return self.result


class FakeLogisticsAgent:
    def __init__(self, result):
        self.result = result
        self.received_requests = []

    def plan(self, request):
        self.received_requests.append(request)
        return self.result


class ResponseCoordinatorTests(unittest.TestCase):
    def test_passes_each_agent_output_forward_and_consolidates_plan(self):
        emergency_output = {
            "status": "analyzed",
            "incident_id": "INC-42",
            "urgency": "high",
            "affected_population": {"count": 30, "source": "provided"},
            "estimated_supplies": [
                {"item": "water", "quantity": 5, "unit": "cases", "basis": "reported need"}
            ],
        }
        supply_output = {
            "status": "partially_allocated",
            "incident_id": "INC-42",
            "allocations": [
                {
                    "item": "water",
                    "quantity": 5,
                    "unit": "cases",
                    "supplier": "Depot A",
                    "supplier_location": "Depot A",
                }
            ],
            "shortages": [{"item": "blankets", "quantity": 2, "unit": "units"}],
            "delivery_status": "not_dispatched",
        }
        logistics_output = {
            "status": "planned",
            "deliveries": [
                {
                    "item": "water",
                    "quantity": 5,
                    "status": "planned",
                    "vehicle": {"vehicle_id": "TRUCK-1", "capacity_kg": 20},
                    "route": {"origin": "Depot A", "destination": "Shelter", "distance_km": 8},
                    "delivery_status": "delivered",
                }
            ],
            "planned_count": 1,
            "blocked_count": 0,
            "dispatch_status": "not_dispatched",
        }
        emergency = FakeEmergencyAgent(emergency_output)
        supply = FakeSupplyAgent(supply_output)
        logistics = FakeLogisticsAgent(logistics_output)
        coordinator = ResponseCoordinator(
            connection=sqlite3.connect(":memory:"),
            emergency_agent=emergency,
            supply_agent=supply,
            logistics_agent=logistics,
        )
        report = {"report_text": "Thirty people require water."}
        execution_events = []
        context = {
            "destination": "Shelter",
            "routes": [
                {
                    "origin": "Depot A",
                    "destination": "Shelter",
                    "distance_km": 8,
                    "travel_time_minutes": 16,
                    "road_condition": "open",
                }
            ],
            "weight_per_unit_kg": {"water|cases": 2},
        }

        result = coordinator.coordinate_response(report, context, execution_callback=execution_events.append)

        self.assertIs(emergency.received_report, report)
        supply_request = supply.received_request
        self.assertIs(supply_request["emergency_analysis"], emergency_output)
        self.assertIs(supply_request["requirements"], emergency_output["estimated_supplies"])
        logistics_request = logistics.received_requests[0]
        self.assertIs(logistics_request["supply_allocation"], supply_output)
        self.assertIs(logistics_request["emergency_analysis"], emergency_output)
        self.assertEqual(logistics_request["shipments"][0]["weight_kg"], 10)
        self.assertEqual(logistics_request["origin"], "Depot A")
        self.assertEqual(result["workflow_status"], "blocked")
        self.assertEqual(result["shortages"], supply_output["shortages"])
        self.assertEqual(result["vehicle_assignment"], [])
        self.assertFalse(result["plan_feasible"])
        self.assertEqual(result["route_information"], context["routes"])
        self.assertEqual(result["order_status"]["status"], "blocked_or_unfulfilled")
        self.assertEqual(result["order_status"]["dispatch_status"], "not_dispatched")
        self.assertEqual(
            result["logistics_plan"]["deliveries"][0]["delivery_status"], "not_dispatched"
        )
        self.assertEqual(len(result["agent_execution"]), 3)
        self.assertEqual(
            [event["agent"] for event in execution_events if event["status"] == "waiting"],
            ["emergency", "supply", "logistics"],
        )
        self.assertTrue(any(event["status"] == "running" and event["agent"] == "emergency" for event in execution_events))
        self.assertTrue(any(event["status"] == "completed" and event["agent"] == "logistics" for event in execution_events))
        json.dumps(result)

    def test_analysis_failure_stops_downstream_agents(self):
        emergency = FakeEmergencyAgent(
            {"status": "error", "error": {"code": "missing_api_key", "message": "not configured"}}
        )
        supply = FakeSupplyAgent({})
        logistics = FakeLogisticsAgent({})
        coordinator = ResponseCoordinator(
            connection=sqlite3.connect(":memory:"),
            emergency_agent=emergency,
            supply_agent=supply,
            logistics_agent=logistics,
        )

        result = coordinator.coordinate_response({"report_text": "Incident report"})

        self.assertEqual(result["workflow_status"], "blocked")
        self.assertIsNone(supply.received_request)
        self.assertEqual(logistics.received_requests, [])
        self.assertEqual(result["order_status"]["dispatch_status"], "not_dispatched")

    def test_zero_allocations_preserve_shortages_and_skip_logistics(self):
        emergency_output = {
            "status": "analyzed",
            "incident_id": "INC-43",
            "estimated_supplies": [{"item": "water", "quantity": 5, "unit": "cases"}],
        }
        supply_output = {
            "status": "unavailable",
            "allocations": [],
            "shortages": [{"item": "water", "quantity": 5, "unit": "cases"}],
        }
        supply = FakeSupplyAgent(supply_output)
        logistics = FakeLogisticsAgent({})
        coordinator = ResponseCoordinator(
            connection=sqlite3.connect(":memory:"),
            emergency_agent=FakeEmergencyAgent(emergency_output),
            supply_agent=supply,
            logistics_agent=logistics,
        )

        result = coordinator.coordinate_response({"report_text": "Water needed"})

        self.assertEqual(result["workflow_status"], "blocked")
        self.assertEqual(result["shortages"], supply_output["shortages"])
        self.assertEqual(result["logistics_plan"]["reason"], "no_allocated_supplies")
        self.assertEqual(logistics.received_requests, [])


if __name__ == "__main__":
    unittest.main()
