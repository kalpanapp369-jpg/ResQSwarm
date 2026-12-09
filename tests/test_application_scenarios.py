"""End-to-end ResQSwarm scenarios using real agents and deterministic Gemini fakes."""

import json
import sqlite3
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

from agents.emergency_agent import EmergencyAgent
from agents.logistics_agent import LogisticsAgent
from agents.supply_agent import SupplyAgent
from coordinator import ResponseCoordinator
from database import (
    create_incident,
    create_relief_order,
    initialize_schema,
    list_agent_executions,
    list_relief_orders,
    transition_relief_order,
)


class FakeGeminiModels:
    def generate_content(self, **kwargs):
        return type(
            "Response",
            (),
            {
                "text": json.dumps(
                    {
                        "affected_population_count": 40,
                        "urgency": "high",
                        "estimated_supplies": [
                            {
                                "item": "water",
                                "quantity": 50,
                                "unit": "cases",
                                "basis": "model estimate; operator request takes precedence",
                            }
                        ],
                        "assumptions": [],
                        "evidence": ["Flood and affected population were provided in the report."],
                    }
                )
            },
        )()


class FakeGeminiClient:
    models = FakeGeminiModels()


class UnavailableGeminiModels:
    def generate_content(self, **kwargs):
        raise RuntimeError("Gemini API is unavailable")


class UnavailableGeminiClient:
    models = UnavailableGeminiModels()


class ApplicationScenarioTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        initialize_schema(self.connection)
        self.coordinator = self.make_coordinator(FakeGeminiClient())

    def tearDown(self):
        self.connection.close()

    def make_coordinator(self, gemini_client):
        return ResponseCoordinator(
            connection=self.connection,
            emergency_agent=EmergencyAgent(client=gemini_client),
            supply_agent=SupplyAgent(self.connection),
            logistics_agent=LogisticsAgent(self.connection),
        )

    @staticmethod
    def report(quantity=10):
        return {
            "incident_id": "FLOOD-TEST-1",
            "disaster_type": "Flood",
            "location": "Riverside",
            "affected_population_count": 40,
            "report_text": "Flooding in Riverside. Forty people require assistance.",
            "requested_supplies": [{"item": "water", "quantity": quantity, "unit": "cases"}],
        }

    @staticmethod
    def logistics_context(road_condition="open"):
        return {
            "destination": "Riverside Shelter",
            "routes": [
                {
                    "origin": "Depot A",
                    "destination": "Riverside Shelter",
                    "distance_km": 12,
                    "travel_time_minutes": 25,
                    "road_condition": road_condition,
                    "road_verification_status": "operator_verified",
                    "source": "verified operations report",
                }
            ],
            "weight_per_unit_kg": {"water|cases": 2},
        }

    def add_stock(self, quantity):
        self.connection.execute(
            """INSERT INTO supplier_inventory (supplier_name, item, quantity, unit, location)
               VALUES ('Supplier A', 'water', ?, 'cases', 'Depot A')""",
            (quantity,),
        )

    def add_vehicle(self, capacity=50):
        self.connection.execute(
            """INSERT INTO vehicles (vehicle_id, vehicle_type, capacity_kg, available, location)
               VALUES ('TRUCK-1', 'truck', ?, 1, 'Depot A')""",
            (capacity,),
        )

    def remaining_stock(self):
        return self.connection.execute(
            "SELECT quantity - allocated_quantity FROM supplier_inventory WHERE item = 'water'"
        ).fetchone()[0]

    def test_normal_flood_with_sufficient_stock_and_capacity(self):
        self.add_stock(20)
        self.add_vehicle(capacity=50)

        result = self.coordinator.coordinate_response(self.report(), self.logistics_context())

        self.assertEqual(result["workflow_status"], "completed")
        self.assertEqual([entry["agent"] for entry in result["agent_execution"]], ["emergency", "supply", "logistics"])
        self.assertEqual(result["supply_allocation"]["allocations"][0]["quantity"], 10)
        self.assertEqual(self.remaining_stock(), 10)
        delivery = result["logistics_plan"]["deliveries"][0]
        self.assertEqual(delivery["vehicle"]["vehicle_id"], "TRUCK-1")
        self.assertEqual(delivery["weight_kg"], 20)
        self.assertLessEqual(delivery["weight_kg"], delivery["vehicle"]["capacity_kg"])
        self.assertEqual(delivery["status"], "planned")
        self.assertEqual(delivery["delivery_status"], "not_dispatched")
        self.assertNotEqual(delivery["delivery_status"], "delivered")
        persisted_executions = list_agent_executions(self.connection, result["run_id"])
        self.assertEqual([row["agent"] for row in persisted_executions], ["emergency", "supply", "logistics"])
        self.assertTrue(all(row["input"] and row["output"] for row in persisted_executions))
        self.assertTrue(all(row["duration_ms"] >= 0 for row in persisted_executions))
        json.dumps(result, allow_nan=False)

    def test_feasible_plan_approval_dispatch_and_delivery_lifecycle(self):
        self.add_stock(20)
        self.add_vehicle(capacity=50)
        incident = create_incident(
            self.connection,
            "Flood",
            "Riverside",
            40,
            "Verified flood report.",
            {"requested_supplies": self.report()["requested_supplies"]},
        )
        report = self.report()
        report["incident_id"] = incident["incident_code"]

        plan = self.coordinator.coordinate_response(report, self.logistics_context())
        self.assertTrue(plan["plan_feasible"])
        order_id = create_relief_order(self.connection, incident["id"], plan)
        self.assertEqual(list_relief_orders(self.connection)[0]["status"], "pending")
        self.assertEqual(self.remaining_stock(), 10)

        transition_relief_order(self.connection, order_id, "approved", "Duty Officer", "Plan reviewed")
        transition_relief_order(self.connection, order_id, "dispatched", "Dispatcher", "Vehicle departed")
        self.assertEqual(self.remaining_stock(), 10)
        on_hand = self.connection.execute(
            "SELECT quantity, allocated_quantity FROM supplier_inventory WHERE item = 'water'"
        ).fetchone()
        self.assertEqual(on_hand, (10.0, 0.0))
        self.assertFalse(self.connection.execute("SELECT available FROM vehicles").fetchone()[0])

        transition_relief_order(self.connection, order_id, "delivered", "Field Lead", "Receipt confirmed")
        self.assertEqual(list_relief_orders(self.connection)[0]["status"], "delivered")
        self.assertTrue(self.connection.execute("SELECT available FROM vehicles").fetchone()[0])

    def test_insufficient_water_reports_shortage_without_overallocation(self):
        self.add_stock(3)
        self.add_vehicle(capacity=50)

        result = self.coordinator.coordinate_response(self.report(quantity=10), self.logistics_context())

        self.assertEqual(result["supply_allocation"]["status"], "partially_allocated")
        self.assertEqual(result["supply_allocation"]["allocations"][0]["quantity"], 3)
        self.assertEqual(result["shortages"], [{"item": "water", "quantity": 7.0, "unit": "cases"}])
        self.assertEqual(self.remaining_stock(), 3)
        self.assertEqual(result["supply_allocation"]["reservation_status"], "released_infeasible_plan")
        self.assertEqual(result["workflow_status"], "blocked")
        self.assertFalse(result["plan_feasible"])
        self.assertNotEqual(result["logistics_plan"]["deliveries"][0]["delivery_status"], "delivered")

    def test_no_available_vehicles_blocks_delivery_plan(self):
        self.add_stock(20)

        result = self.coordinator.coordinate_response(self.report(), self.logistics_context())

        self.assertEqual(result["workflow_status"], "blocked")
        self.assertEqual(result["logistics_plan"]["deliveries"][0]["reason"], "no_available_vehicle")
        self.assertEqual(result["vehicle_assignment"], [])
        self.assertEqual(result["order_status"]["dispatch_status"], "not_dispatched")

    def test_vehicle_capacity_below_shipment_weight_blocks_plan(self):
        self.add_stock(20)
        self.add_vehicle(capacity=10)

        result = self.coordinator.coordinate_response(self.report(), self.logistics_context())

        self.assertEqual(
            result["logistics_plan"]["deliveries"][0]["reason"],
            "vehicle_capacity_insufficient",
        )
        self.assertEqual(result["vehicle_assignment"], [])
        self.assertEqual(result["logistics_plan"]["dispatch_status"], "not_dispatched")

    def test_blocked_route_prevents_vehicle_assignment(self):
        self.add_stock(20)
        self.add_vehicle()

        result = self.coordinator.coordinate_response(
            self.report(), self.logistics_context(road_condition="closed")
        )

        self.assertEqual(result["logistics_plan"]["deliveries"][0]["reason"], "road_closed")
        self.assertEqual(result["vehicle_assignment"], [])
        self.assertEqual(result["logistics_plan"]["planned_count"], 0)

    def test_missing_weather_is_explicit_and_does_not_invent_conditions(self):
        self.add_stock(20)
        self.add_vehicle()

        result = self.coordinator.coordinate_response(self.report(), self.logistics_context())

        self.assertEqual(result["weather_information"]["status"], "unknown")
        self.assertIsNone(result["weather_information"]["conditions"])
        self.assertNotIn("weather", result["emergency_details"]["analysis"])
        self.assertEqual(result["logistics_plan"]["status"], "planned")

    def test_invalid_emergency_input_returns_error_without_crashing(self):
        result = self.coordinator.coordinate_response({})

        self.assertEqual(result["workflow_status"], "blocked")
        self.assertEqual(result["emergency_details"]["analysis"]["status"], "error")
        self.assertEqual(result["emergency_details"]["analysis"]["error"]["code"], "insufficient_data")
        self.assertIsNone(result["supply_allocation"])
        self.assertIsNone(result["logistics_plan"])

    def test_gemini_unavailable_is_reported_and_stops_downstream_agents(self):
        self.add_stock(20)
        self.add_vehicle()
        self.coordinator = self.make_coordinator(UnavailableGeminiClient())

        result = self.coordinator.coordinate_response(self.report(), self.logistics_context())

        self.assertEqual(result["workflow_status"], "blocked")
        self.assertEqual(result["emergency_details"]["analysis"]["error"]["code"], "model_request_failed")
        self.assertIsNone(result["supply_allocation"])
        self.assertIsNone(result["logistics_plan"])
        self.assertEqual(self.remaining_stock(), 20)
        self.assertEqual(result["order_status"]["dispatch_status"], "not_dispatched")
        executions = list_agent_executions(self.connection, result["run_id"])
        self.assertEqual(len(executions), 1)
        self.assertEqual(executions[0]["status"], "failed")
        self.assertIn("Gemini API is unavailable", executions[0]["error_message"])

    def test_streamlit_application_loads_without_exceptions(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        app = AppTest.from_file(str(app_path)).run(timeout=30)

        self.assertEqual(list(app.exception), [])
        for page in (
            "Overview",
            "Emergency Reports",
            "AI Agent Monitor",
            "Supplier Management",
            "Vehicle Fleet",
            "Route Intelligence",
            "Relief Delivery Management",
            "System Logs",
        ):
            app.radio[0].set_value(page).run(timeout=30)
            self.assertEqual(list(app.exception), [], f"{page} raised a Streamlit exception")


if __name__ == "__main__":
    unittest.main()
