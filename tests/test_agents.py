"""Focused tests for ResQSwarm's emergency, supply, and logistics agents."""

import json
import sqlite3
import unittest

from agents.emergency_agent import EmergencyAgent
from agents.logistics_agent import LogisticsAgent
from agents.supply_agent import SupplyAgent
from coordinator import ResponseCoordinator
from database import initialize_schema


class FakeModels:
    def __init__(self, response_text: str) -> None:
        self.response_text = response_text

    def generate_content(self, **kwargs):
        return type("Response", (), {"text": self.response_text})()


class FakeGeminiClient:
    def __init__(self, response_text: str) -> None:
        self.models = FakeModels(response_text)


class EmergencyAgentTests(unittest.TestCase):
    def test_analyze_validates_gemini_output_and_preserves_known_population(self):
        response = {
            "affected_population_count": 999,
            "urgency": "high",
            "estimated_supplies": [
                {"item": "water", "quantity": 20, "unit": "liters", "basis": "reported need"}
            ],
            "assumptions": ["Distribution rate is not verified."],
            "evidence": ["Ten residents reported."],
        }
        agent = EmergencyAgent(client=FakeGeminiClient(json.dumps(response)))

        result = agent.analyze(
            {"incident_id": "INC-1", "report_text": "Ten residents need assistance.", "affected_population_count": 10}
        )

        self.assertEqual(result["status"], "analyzed")
        self.assertEqual(result["affected_population"], {"count": 10, "source": "provided"})
        self.assertFalse(result["inventory_checked"])
        json.dumps(result)

    def test_analyze_reports_malformed_model_output(self):
        agent = EmergencyAgent(client=FakeGeminiClient("not json"))

        result = agent.analyze({"report_text": "Flooding reported."})

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"]["code"], "invalid_model_response")

    def test_analyze_requires_report_text(self):
        result = EmergencyAgent(client=FakeGeminiClient("{} ")).analyze({})

        self.assertEqual(result["error"]["code"], "insufficient_data")


class SupplyAgentTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        initialize_schema(self.connection)
        self.connection.executemany(
            """INSERT INTO supplier_inventory (supplier_name, item, quantity, unit, location)
               VALUES (?, ?, ?, ?, ?)""",
            [
                ("Depot A", "Water", 4, "liters", "North"),
                ("Depot B", "water", 3, "Liters", "South"),
            ],
        )

    def tearDown(self):
        self.connection.close()

    def test_allocate_reserves_inventory_and_reports_shortage(self):
        result = SupplyAgent(self.connection).allocate(
            {"incident_id": "INC-2", "requirements": [{"item": "water", "quantity": 10, "unit": "liters"}]}
        )

        self.assertEqual(result["status"], "partially_allocated")
        self.assertEqual(sum(row["quantity"] for row in result["allocations"]), 7)
        self.assertEqual(result["shortages"], [{"item": "water", "quantity": 3.0, "unit": "liters"}])
        self.assertEqual(result["delivery_status"], "not_dispatched")
        remaining = self.connection.execute(
            "SELECT SUM(quantity - allocated_quantity) FROM supplier_inventory"
        ).fetchone()[0]
        self.assertEqual(remaining, 0)
        allocated = self.connection.execute(
            "SELECT SUM(allocated_quantity) FROM supplier_inventory"
        ).fetchone()[0]
        self.assertEqual(allocated, 7)
        json.dumps(result)

    def test_allocate_rejects_invalid_quantity(self):
        result = SupplyAgent(self.connection).allocate(
            {"requirements": [{"item": "water", "quantity": -1, "unit": "liters"}]}
        )

        self.assertEqual(result["status"], "error")
        self.assertEqual(self.connection.execute("SELECT SUM(quantity) FROM supplier_inventory").fetchone()[0], 7)

    def test_repeated_allocations_never_exceed_reported_stock(self):
        connection = sqlite3.connect(":memory:")
        initialize_schema(connection)
        connection.execute(
            """INSERT INTO supplier_inventory (supplier_name, item, quantity, unit, location)
               VALUES ('Depot', 'water', 5, 'cases', 'North')"""
        )
        agent = SupplyAgent(connection)
        first = agent.allocate({"incident_id": "INC-A", "requirements": [{"item": "water", "quantity": 4, "unit": "cases"}]})
        second = agent.allocate({"incident_id": "INC-B", "requirements": [{"item": "water", "quantity": 4, "unit": "cases"}]})

        self.assertEqual(first["allocations"][0]["quantity"], 4)
        self.assertEqual(second["allocations"][0]["quantity"], 1)
        self.assertEqual(second["shortages"][0]["quantity"], 3)
        totals = connection.execute(
            "SELECT quantity, allocated_quantity FROM supplier_inventory"
        ).fetchone()
        self.assertEqual(totals, (5.0, 5.0))
        connection.close()


class LogisticsAgentTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        initialize_schema(self.connection)
        self.connection.execute(
            """INSERT INTO vehicles (vehicle_id, vehicle_type, capacity_kg, available, location)
               VALUES ('TRUCK-1', 'truck', 50, 1, 'Depot')"""
        )

    def tearDown(self):
        self.connection.close()

    @staticmethod
    def request(weight_kg=40, road_condition="open"):
        return {
            "incident_id": "INC-3",
            "origin": "Depot",
            "destination": "Shelter",
            "shipments": [{"item": "water", "quantity": 20, "unit": "cases", "weight_kg": weight_kg}],
            "routes": [
                {
                    "origin": "Depot",
                    "destination": "Shelter",
                    "distance_km": 12,
                    "travel_time_minutes": 25,
                    "road_condition": road_condition,
                    "road_verification_status": "operator_verified",
                    "source": "operations report",
                }
            ],
        }

    def test_plan_requires_route_and_capacity_and_never_claims_delivery(self):
        agent = LogisticsAgent(self.connection)

        planned = agent.plan(self.request())
        self.assertEqual(planned["status"], "planned")
        self.assertEqual(planned["deliveries"][0]["vehicle"]["vehicle_id"], "TRUCK-1")
        self.assertEqual(planned["deliveries"][0]["delivery_status"], "not_dispatched")

        blocked_road = agent.plan(self.request(road_condition="closed"))
        self.assertEqual(blocked_road["deliveries"][0]["reason"], "road_closed")
        too_heavy = agent.plan(self.request(weight_kg=75))
        self.assertEqual(too_heavy["deliveries"][0]["reason"], "vehicle_capacity_insufficient")
        json.dumps(planned)

    def test_plan_does_not_infer_missing_route_or_weight(self):
        agent = LogisticsAgent(self.connection)
        no_route_request = self.request()
        no_route_request["routes"] = []
        no_route = agent.plan(no_route_request)
        self.assertEqual(no_route["deliveries"][0]["reason"], "route_information_missing")

        unknown_weight = agent.plan(self.request(weight_kg=None))
        self.assertEqual(unknown_weight["deliveries"][0]["reason"], "shipment_weight_unknown")

        unverified_request = self.request()
        unverified_request["routes"][0]["road_verification_status"] = "unverified"
        unverified = agent.plan(unverified_request)
        self.assertEqual(unverified["deliveries"][0]["reason"], "road_condition_unverified")

        closure_request = self.request()
        closure_request["known_road_closures"] = [
            {"origin": "Depot", "destination": "Shelter", "active": True}
        ]
        closed_by_register = agent.plan(closure_request)
        self.assertEqual(closed_by_register["deliveries"][0]["reason"], "known_road_closure")


class CoordinatorTests(unittest.TestCase):
    def test_database_agents_share_initialized_connection(self):
        connection = sqlite3.connect(":memory:")
        coordinator = ResponseCoordinator(connection)

        self.assertIs(coordinator.supply_agent.connection, connection)
        self.assertIs(coordinator.logistics_agent.connection, connection)
        table_names = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        self.assertTrue({"supplier_inventory", "vehicles"}.issubset(table_names))
        connection.close()


if __name__ == "__main__":
    unittest.main()
