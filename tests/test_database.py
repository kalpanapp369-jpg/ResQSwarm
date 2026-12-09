"""Tests for persisted incident, resource, and relief-order workflows."""

import sqlite3
import unittest

from database import (
    add_road_closure,
    add_inventory_item,
    add_vehicle,
    create_incident,
    create_relief_order,
    create_supplier,
    delete_inventory_item,
    delete_supplier,
    delete_vehicle,
    initialize_schema,
    list_incidents,
    list_inventory,
    list_order_events,
    list_road_closures,
    list_relief_orders,
    list_suppliers,
    list_vehicles,
    set_vehicle_availability,
    set_road_closure_active,
    transition_relief_order,
    update_supplier,
    update_vehicle,
    update_inventory_quantity,
)


class DatabaseWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        initialize_schema(self.connection)

    def tearDown(self):
        self.connection.close()

    def test_incident_order_audit_and_guarded_lifecycle(self):
        incident = create_incident(self.connection, "Flood", "Riverside", 20, "Verified report")
        inventory_id = self.connection.execute(
            """INSERT INTO supplier_inventory (supplier_name, item, quantity, allocated_quantity, unit, location)
               VALUES ('Depot', 'Water', 5, 2, 'cases', 'North')"""
        ).lastrowid
        reservation_id = self.connection.execute(
            """INSERT INTO inventory_allocations (inventory_id, incident_code, quantity, status, created_at)
               VALUES (?, ?, 2, 'reserved', '2026-12-09T00:00:00+00:00')""",
            (inventory_id, incident["incident_code"]),
        ).lastrowid
        self.connection.execute(
            """INSERT INTO vehicles (vehicle_id, vehicle_type, capacity_kg, available, location)
               VALUES ('TRUCK-1', 'truck', 50, 1, 'North')"""
        )
        plan = {
            "plan_feasible": True,
            "planned_count": 1,
            "vehicle_assignment": [{"vehicle_id": "TRUCK-1"}],
            "supply_allocation": {
                "allocations": [
                    {
                        "inventory_id": inventory_id,
                        "reservation_id": reservation_id,
                        "quantity": 2,
                    }
                ]
            },
        }
        order_id = create_relief_order(self.connection, incident["id"], plan)

        self.assertEqual(list_incidents(self.connection)[0]["incident_code"], incident["incident_code"])
        self.assertEqual(list_relief_orders(self.connection)[0]["status"], "pending")
        self.assertEqual(list_vehicles(self.connection)[0]["current_assignment"], f"RO-{order_id:05d}")
        with self.assertRaises(ValueError):
            transition_relief_order(self.connection, order_id, "delivered", "Officer")

        transition_relief_order(self.connection, order_id, "approved", "Officer", "Reviewed plan")
        with self.assertRaises(ValueError):
            transition_relief_order(self.connection, order_id, "approved", "Officer")
        transition_relief_order(self.connection, order_id, "dispatched", "Dispatcher")
        inventory = self.connection.execute(
            "SELECT quantity, allocated_quantity FROM supplier_inventory WHERE id = ?", (inventory_id,)
        ).fetchone()
        self.assertEqual(inventory, (3.0, 0.0))
        self.assertFalse(list_vehicles(self.connection)[0]["available"])
        transition_relief_order(self.connection, order_id, "delivered", "Field lead")

        order = list_relief_orders(self.connection)[0]
        self.assertEqual(order["status"], "delivered")
        self.assertTrue(list_vehicles(self.connection)[0]["available"])
        self.assertIsNone(list_vehicles(self.connection)[0]["current_assignment"])
        self.assertEqual(len(list_order_events(self.connection, order_id)), 4)
        self.assertEqual(list_order_events(self.connection, order_id)[-1]["actor"], "Field lead")

    def test_supplier_and_vehicle_management_reads_written_values(self):
        add_inventory_item(self.connection, "Depot", "Water", 15, "cases", "North")
        add_vehicle(self.connection, "TRUCK-4", "truck", 1200, "North")
        stock = list_inventory(self.connection)[0]
        vehicle = list_vehicles(self.connection)[0]

        update_inventory_quantity(self.connection, stock["id"], 9)
        set_vehicle_availability(self.connection, vehicle["vehicle_id"], False)

        self.assertEqual(list_inventory(self.connection)[0]["quantity"], 9)
        self.assertFalse(list_vehicles(self.connection)[0]["available"])

    def test_supplier_vehicle_and_closure_crud_respects_references(self):
        supplier_id = create_supplier(self.connection, "Partner", "Depot", "A. Contact", "a@example.invalid")
        add_inventory_item(self.connection, "Partner", "Food", 12, "boxes", "Depot", supplier_id=supplier_id)
        with self.assertRaises(ValueError):
            delete_supplier(self.connection, supplier_id)
        update_supplier(self.connection, supplier_id, "Partner Updated", "Depot 2", "B. Contact")
        self.assertEqual(list_suppliers(self.connection)[0]["name"], "Partner Updated")
        self.assertEqual(list_inventory(self.connection)[0]["supplier"], "Partner Updated")
        inventory_id = list_inventory(self.connection)[0]["id"]
        delete_inventory_item(self.connection, inventory_id)
        delete_supplier(self.connection, supplier_id)
        self.assertEqual(list_suppliers(self.connection), [])

        add_vehicle(self.connection, "VAN-9", "van", 750, "Depot")
        update_vehicle(self.connection, "VAN-9", "cargo van", 900, "Depot 2")
        self.assertEqual(list_vehicles(self.connection)[0]["capacity_kg"], 900)
        delete_vehicle(self.connection, "VAN-9")
        self.assertEqual(list_vehicles(self.connection), [])

        closure_id = add_road_closure(self.connection, "A", "B", "Bridge closed", "Operator report")
        self.assertTrue(list_road_closures(self.connection, active_only=True)[0]["active"])
        set_road_closure_active(self.connection, closure_id, False)
        self.assertEqual(list_road_closures(self.connection, active_only=True), [])


if __name__ == "__main__":
    unittest.main()
