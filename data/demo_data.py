"""One-time demo dataset controls; demo rows are marked and reset independently."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from data.sample_data import (
    DEMO_INCIDENTS,
    DEMO_INVENTORY,
    DEMO_ROAD_CLOSURES,
    DEMO_SUPPLIERS,
    DEMO_VEHICLES,
)

DEMO_VERSION = "2026-12-09-v1"


def initialize_demo_data(connection: sqlite3.Connection) -> bool:
    """Insert the demo set once; return False when it was already initialized."""
    if connection.execute("SELECT 1 FROM app_metadata WHERE key = 'demo_data_version'").fetchone():
        return False

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connection:
        supplier_ids: dict[str, int] = {}
        for supplier in DEMO_SUPPLIERS:
            connection.execute(
                """INSERT OR IGNORE INTO suppliers
                   (name, location, contact_name, email, phone, notes, is_demo, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, 1, ?)""",
                (
                    supplier["name"], supplier["location"], supplier["contact_name"],
                    supplier["email"], supplier["phone"], supplier["notes"], now,
                ),
            )
            row = connection.execute(
                "SELECT id FROM suppliers WHERE name = ? AND location = ?",
                (supplier["name"], supplier["location"]),
            ).fetchone()
            supplier_ids[supplier["name"]] = int(row[0])

        for item in DEMO_INVENTORY:
            connection.execute(
                """INSERT INTO supplier_inventory
                   (supplier_name, item, quantity, unit, location, supplier_id, is_demo)
                   VALUES (?, ?, ?, ?, ?, ?, 1)""",
                (
                    item["supplier"], item["item"], item["quantity"], item["unit"],
                    item["location"], supplier_ids[item["supplier"]],
                ),
            )

        for vehicle in DEMO_VEHICLES:
            connection.execute(
                """INSERT OR IGNORE INTO vehicles
                   (vehicle_id, vehicle_type, capacity_kg, available, location, is_demo)
                   VALUES (?, ?, ?, 1, ?, 1)""",
                (vehicle["vehicle_id"], vehicle["vehicle_type"], vehicle["capacity_kg"], vehicle["location"]),
            )

        for index, incident in enumerate(DEMO_INCIDENTS, start=1):
            details = incident["details"]
            connection.execute(
                """INSERT OR IGNORE INTO emergency_incidents
                   (incident_code, disaster_type, location, affected_population, report_text, created_at,
                    severity, priority, verified_impacts_json, requested_supplies_json,
                    route_information_json, weather_observations_json, is_demo)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (
                    f"DEMO-INC-{index:02d}", incident["disaster_type"], incident["location"],
                    incident["affected_population"], incident["report_text"], now,
                    details["severity"], details["priority"],
                    json.dumps(details["verified_impacts"]),
                    json.dumps(details["requested_supplies"]),
                    json.dumps(details["route_information"]),
                    json.dumps(details["weather_observations"]),
                ),
            )

        for closure in DEMO_ROAD_CLOSURES:
            connection.execute(
                """INSERT INTO known_road_closures
                   (origin, destination, details, source, active, is_demo, created_at)
                   VALUES (?, ?, ?, ?, 1, 1, ?)""",
                (closure["origin"], closure["destination"], closure["details"], closure["source"], now),
            )
        connection.execute(
            "INSERT INTO app_metadata (key, value) VALUES ('demo_data_version', ?)",
            (DEMO_VERSION,),
        )
    return True


def reset_demo_data(connection: sqlite3.Connection) -> int:
    """Delete only demo-marked rows and clear the one-time seed marker."""
    with connection:
        demo_incident_ids = [
            row[0]
            for row in connection.execute(
                "SELECT id FROM emergency_incidents WHERE is_demo = 1"
            ).fetchall()
        ]
        demo_incident_codes = [
            row[0]
            for row in connection.execute(
                "SELECT incident_code FROM emergency_incidents WHERE is_demo = 1"
            ).fetchall()
        ]
        demo_order_ids = [
            row[0]
            for row in connection.execute("SELECT id FROM relief_orders WHERE is_demo = 1").fetchall()
        ]
        if demo_incident_ids:
            placeholders = ",".join("?" for _ in demo_incident_ids)
            live_orders = connection.execute(
                f"""SELECT COUNT(*) FROM relief_orders WHERE is_demo = 0
                    AND incident_id IN ({placeholders})""",
                tuple(demo_incident_ids),
            ).fetchone()[0]
            if live_orders:
                raise ValueError("Demo incidents have non-demo relief orders; resolve them before resetting demo data.")
        protected_reservations = connection.execute(
            """SELECT COUNT(*) FROM inventory_allocations AS a
               JOIN supplier_inventory AS i ON i.id = a.inventory_id
               WHERE i.is_demo = 1 AND a.is_demo = 0"""
        ).fetchone()[0]
        if protected_reservations:
            raise ValueError("Demo inventory has non-demo allocation history and cannot be reset safely.")
        demo_allocations = connection.execute(
            """SELECT inventory_id, quantity, status FROM inventory_allocations WHERE is_demo = 1"""
        ).fetchall()
        for inventory_id, quantity, allocation_status in demo_allocations:
            if allocation_status == "reserved":
                connection.execute(
                    """UPDATE supplier_inventory SET allocated_quantity = allocated_quantity - ?
                       WHERE id = ? AND allocated_quantity >= ?""",
                    (quantity, inventory_id, quantity),
                )
            elif allocation_status == "dispatched":
                connection.execute(
                    "UPDATE supplier_inventory SET quantity = quantity + ? WHERE id = ?",
                    (quantity, inventory_id),
                )
        for order_id in demo_order_ids:
            connection.execute("DELETE FROM relief_order_events WHERE order_id = ?", (order_id,))
            connection.execute("DELETE FROM relief_order_approvals WHERE order_id = ?", (order_id,))
        for order_id in demo_order_ids:
            connection.execute(
                """UPDATE vehicles SET current_assignment = NULL, available = 1
                         WHERE current_assignment = ?""",
                (f"RO-{order_id:05d}",),
            )
        connection.execute("DELETE FROM inventory_allocations WHERE is_demo = 1")
        connection.execute("DELETE FROM relief_orders WHERE is_demo = 1")
        connection.execute("DELETE FROM supplier_inventory WHERE is_demo = 1")
        connection.execute("DELETE FROM vehicles WHERE is_demo = 1 AND current_assignment IS NULL")
        connection.execute("DELETE FROM known_road_closures WHERE is_demo = 1")
        if demo_incident_codes:
            placeholders = ",".join("?" for _ in demo_incident_codes)
            connection.execute(
                f"DELETE FROM inventory_allocations WHERE incident_code IN ({placeholders}) AND is_demo = 1",
                tuple(demo_incident_codes),
            )
            connection.execute(
                f"DELETE FROM agent_executions WHERE incident_code IN ({placeholders}) AND is_demo = 1",
                tuple(demo_incident_codes),
            )
        connection.execute("DELETE FROM emergency_incidents WHERE is_demo = 1")
        connection.execute(
            """DELETE FROM suppliers WHERE is_demo = 1
               AND NOT EXISTS (SELECT 1 FROM supplier_inventory WHERE supplier_id = suppliers.id)"""
        )
        connection.execute("DELETE FROM app_metadata WHERE key = 'demo_data_version'")
    return len(demo_incident_codes) + len(demo_order_ids)
