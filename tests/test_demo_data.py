"""Tests for one-time demo initialization and scoped reset safety."""

import sqlite3
import unittest

from data.demo_data import initialize_demo_data, reset_demo_data
from database import (
    add_inventory_item,
    add_vehicle,
    create_supplier,
    create_relief_order,
    initialize_schema,
    list_incidents,
    list_inventory,
    list_relief_orders,
    list_suppliers,
    list_vehicles,
    transition_relief_order,
)


class DemoDataTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        initialize_schema(self.connection)

    def tearDown(self):
        self.connection.close()

    def test_seed_is_idempotent_and_reset_preserves_user_records(self):
        self.assertTrue(initialize_demo_data(self.connection))
        self.assertFalse(initialize_demo_data(self.connection))
        self.assertEqual(len([row for row in list_incidents(self.connection) if row["is_demo"]]), 2)
        self.assertEqual(len([row for row in list_inventory(self.connection) if row["is_demo"]]), 5)
        self.assertEqual(len([row for row in list_vehicles(self.connection) if row["is_demo"]]), 3)

        supplier_id = create_supplier(self.connection, "Local Partner", "Town")
        add_inventory_item(self.connection, "Local Partner", "Food", 12, "boxes", "Town", supplier_id=supplier_id)
        add_vehicle(self.connection, "LOCAL-1", "van", 600, "Town")
        reset_demo_data(self.connection)

        self.assertEqual([row["name"] for row in list_suppliers(self.connection)], ["Local Partner"])
        self.assertEqual([row["item"] for row in list_inventory(self.connection)], ["Food"])
        self.assertEqual([row["vehicle_id"] for row in list_vehicles(self.connection)], ["LOCAL-1"])
        self.assertEqual(list_incidents(self.connection), [])

    def test_reset_refuses_to_delete_demo_incident_with_live_order(self):
        initialize_demo_data(self.connection)
        demo_incident = next(row for row in list_incidents(self.connection) if row["is_demo"])
        self.connection.execute(
            """INSERT INTO relief_orders (incident_id, status, plan_json, created_at, updated_at, is_demo)
               VALUES (?, 'pending', '{}', '2026-12-09', '2026-12-09', 0)""",
            (demo_incident["id"],),
        )

        with self.assertRaises(ValueError):
            reset_demo_data(self.connection)

        self.assertEqual(len(list_incidents(self.connection)), 2)
        self.assertEqual(len(list_vehicles(self.connection)), 3)

    def test_reset_removes_dispatched_demo_order_and_restores_demo_stock(self):
        initialize_demo_data(self.connection)
        incident = next(row for row in list_incidents(self.connection) if row["is_demo"])
        stock = next(
            row for row in list_inventory(self.connection)
            if row["supplier"] == "Northbank Relief Depot" and row["item"] == "Drinking water"
        )
        self.connection.execute(
            "UPDATE supplier_inventory SET allocated_quantity = 10 WHERE id = ?", (stock["id"],)
        )
        reservation_id = self.connection.execute(
            """INSERT INTO inventory_allocations
               (inventory_id, incident_code, quantity, status, is_demo, created_at)
               VALUES (?, ?, 10, 'reserved', 1, '2026-12-09')""",
            (stock["id"], incident["incident_code"]),
        ).lastrowid
        plan = {
            "plan_feasible": True,
            "vehicle_assignment": [{"vehicle_id": "DEMO-TRUCK-01", "capacity_kg": 3200}],
            "supply_allocation": {
                "allocations": [{"inventory_id": stock["id"], "reservation_id": reservation_id, "quantity": 10}]
            },
        }
        order_id = create_relief_order(self.connection, incident["id"], plan)
        transition_relief_order(self.connection, order_id, "approved", "Demo Operator")
        transition_relief_order(self.connection, order_id, "dispatched", "Demo Dispatcher")
        self.assertEqual(list_relief_orders(self.connection)[0]["status"], "dispatched")

        reset_demo_data(self.connection)

        self.assertEqual(list_relief_orders(self.connection), [])
        self.assertEqual(list_incidents(self.connection), [])
        self.assertEqual(list_inventory(self.connection), [])
        self.assertEqual(list_vehicles(self.connection), [])

    def test_reset_restores_user_stock_used_by_demo_allocations(self):
        initialize_demo_data(self.connection)
        incident = next(row for row in list_incidents(self.connection) if row["is_demo"])
        supplier_id = create_supplier(self.connection, "Local Partner", "Town")
        add_inventory_item(self.connection, "Local Partner", "Water", 10, "cases", "Town", supplier_id=supplier_id)
        inventory_id = next(row["id"] for row in list_inventory(self.connection) if row["item"] == "Water")
        with self.connection:
            self.connection.execute(
                "UPDATE supplier_inventory SET allocated_quantity = 2 WHERE id = ?", (inventory_id,)
            )
            self.connection.execute(
                """INSERT INTO inventory_allocations
                   (inventory_id, incident_code, quantity, status, is_demo, created_at)
                   VALUES (?, ?, 2, 'reserved', 1, '2026-12-09')""",
                (inventory_id, incident["incident_code"]),
            )
            self.connection.execute(
                "UPDATE supplier_inventory SET quantity = 9 WHERE id = ?", (inventory_id,)
            )
            self.connection.execute(
                """INSERT INTO inventory_allocations
                   (inventory_id, incident_code, quantity, status, is_demo, created_at)
                   VALUES (?, ?, 1, 'dispatched', 1, '2026-12-09')""",
                (inventory_id, incident["incident_code"]),
            )

        reset_demo_data(self.connection)

        stock = next(row for row in list_inventory(self.connection) if row["item"] == "Water")
        self.assertEqual(stock["quantity"], 10)
        self.assertEqual(stock["allocated_quantity"], 0)
        self.assertEqual(stock["available_quantity"], 10)


if __name__ == "__main__":
    unittest.main()
