"""SQLite connection helpers for ResQSwarm."""

import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def get_connection(database_path: str | Path = "resqswarm.db") -> sqlite3.Connection:
    """Open a SQLite connection to the ResQSwarm database."""
    return sqlite3.connect(database_path, timeout=30, check_same_thread=False)


def initialize_schema(connection: sqlite3.Connection) -> None:
    """Create current tables and migrate existing ResQSwarm databases additively."""
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            location TEXT NOT NULL DEFAULT '',
            contact_name TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '',
            phone TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
            created_at TEXT NOT NULL,
            UNIQUE(name, location)
        );
        CREATE TABLE IF NOT EXISTS supplier_inventory (
            id INTEGER PRIMARY KEY,
            supplier_name TEXT NOT NULL,
            item TEXT NOT NULL,
            quantity REAL NOT NULL CHECK (quantity >= 0),
            unit TEXT NOT NULL,
            location TEXT
        );
        CREATE TABLE IF NOT EXISTS inventory_allocations (
            id INTEGER PRIMARY KEY,
            inventory_id INTEGER NOT NULL REFERENCES supplier_inventory(id),
            incident_code TEXT NOT NULL,
            quantity REAL NOT NULL CHECK (quantity > 0),
            status TEXT NOT NULL CHECK (status IN ('reserved', 'dispatched', 'released')),
            order_id INTEGER REFERENCES relief_orders(id),
            is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS vehicles (
            id INTEGER PRIMARY KEY,
            vehicle_id TEXT NOT NULL UNIQUE,
            vehicle_type TEXT NOT NULL,
            capacity_kg REAL NOT NULL CHECK (capacity_kg >= 0),
            available INTEGER NOT NULL DEFAULT 1 CHECK (available IN (0, 1)),
            location TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS emergency_incidents (
            id INTEGER PRIMARY KEY,
            incident_code TEXT NOT NULL UNIQUE,
            disaster_type TEXT NOT NULL,
            location TEXT NOT NULL,
            affected_population INTEGER NOT NULL CHECK (affected_population >= 0),
            report_text TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS relief_orders (
            id INTEGER PRIMARY KEY,
            incident_id INTEGER NOT NULL REFERENCES emergency_incidents(id),
            status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'dispatched', 'delivered')),
            plan_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS relief_order_events (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES relief_orders(id),
            from_status TEXT,
            to_status TEXT NOT NULL,
            actor TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS relief_order_approvals (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES relief_orders(id),
            approved INTEGER NOT NULL CHECK (approved IN (0, 1)),
            operator TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS agent_executions (
            id INTEGER PRIMARY KEY,
            run_id TEXT NOT NULL,
            incident_code TEXT,
            sequence INTEGER NOT NULL,
            agent_name TEXT NOT NULL,
            status TEXT NOT NULL,
            input_json TEXT NOT NULL,
            output_json TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            duration_ms REAL NOT NULL,
            error_message TEXT
        );
        CREATE TABLE IF NOT EXISTS system_logs (
            id INTEGER PRIMARY KEY,
            level TEXT NOT NULL,
            source TEXT NOT NULL,
            message TEXT NOT NULL,
            incident_code TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS app_metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS known_road_closures (
            id INTEGER PRIMARY KEY,
            origin TEXT NOT NULL,
            destination TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
            is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_orders_status ON relief_orders(status);
        CREATE INDEX IF NOT EXISTS idx_inventory_allocations_incident ON inventory_allocations(incident_code, status);
        CREATE INDEX IF NOT EXISTS idx_agent_executions_run ON agent_executions(run_id, sequence);
        CREATE INDEX IF NOT EXISTS idx_system_logs_created ON system_logs(created_at DESC);
        """
    )
    _ensure_column(connection, "supplier_inventory", "supplier_id", "INTEGER REFERENCES suppliers(id)")
    _ensure_column(connection, "supplier_inventory", "allocated_quantity", "REAL NOT NULL DEFAULT 0 CHECK (allocated_quantity >= 0)")
    _ensure_column(connection, "supplier_inventory", "is_demo", "INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1))")
    _ensure_column(connection, "vehicles", "current_assignment", "TEXT")
    _ensure_column(connection, "vehicles", "is_demo", "INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1))")
    _ensure_column(connection, "emergency_incidents", "severity", "TEXT NOT NULL DEFAULT 'unknown'")
    _ensure_column(connection, "emergency_incidents", "priority", "TEXT NOT NULL DEFAULT 'unknown'")
    _ensure_column(connection, "emergency_incidents", "verified_impacts_json", "TEXT NOT NULL DEFAULT '[]'")
    _ensure_column(connection, "emergency_incidents", "requested_supplies_json", "TEXT NOT NULL DEFAULT '[]'")
    _ensure_column(connection, "emergency_incidents", "route_information_json", "TEXT NOT NULL DEFAULT '[]'")
    _ensure_column(connection, "emergency_incidents", "weight_information_json", "TEXT NOT NULL DEFAULT '{}'")
    _ensure_column(connection, "emergency_incidents", "road_blockages_json", "TEXT NOT NULL DEFAULT '[]'")
    _ensure_column(connection, "emergency_incidents", "weather_observations_json", "TEXT NOT NULL DEFAULT '{}'")
    _ensure_column(connection, "emergency_incidents", "is_demo", "INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1))")
    _ensure_column(connection, "relief_orders", "is_demo", "INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1))")
    _ensure_column(connection, "agent_executions", "is_demo", "INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1))")
    _migrate_legacy_suppliers(connection)


def _ensure_column(
    connection: sqlite3.Connection, table: str, column: str, declaration: str
) -> None:
    columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
    if column not in columns:
        connection.execute(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {declaration}')


def _migrate_legacy_suppliers(connection: sqlite3.Connection) -> None:
    now = _utc_now()
    with connection:
        connection.execute(
            """INSERT OR IGNORE INTO suppliers (name, location, created_at)
               SELECT DISTINCT supplier_name, COALESCE(location, ''), ?
               FROM supplier_inventory WHERE TRIM(supplier_name) <> ''""",
            (now,),
        )
        connection.execute(
            """UPDATE supplier_inventory
               SET supplier_id = (
                   SELECT suppliers.id FROM suppliers
                   WHERE suppliers.name = supplier_inventory.supplier_name
                     AND suppliers.location = COALESCE(supplier_inventory.location, '')
               )
               WHERE supplier_id IS NULL"""
        )


def initialize_database(database_path: str | Path = "resqswarm.db") -> sqlite3.Connection:
    """Open the database and ensure the agent tables exist."""
    connection = get_connection(database_path)
    initialize_schema(connection)
    return connection


def create_incident(
    connection: sqlite3.Connection,
    disaster_type: str,
    location: str,
    affected_population: int,
    report_text: str,
    details: dict[str, Any] | None = None,
    is_demo: bool = False,
) -> dict[str, Any]:
    """Persist a submitted incident and return its generated code and row id."""
    now = _utc_now()
    incident_code = f"RSQ-{uuid.uuid4().hex[:8].upper()}"
    details = details if isinstance(details, dict) else {}
    with connection:
        cursor = connection.execute(
            """INSERT INTO emergency_incidents
               (incident_code, disaster_type, location, affected_population, report_text, created_at,
                severity, priority, verified_impacts_json, requested_supplies_json,
                route_information_json, weight_information_json, road_blockages_json,
                weather_observations_json, is_demo)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                incident_code,
                disaster_type,
                location,
                affected_population,
                report_text,
                now,
                str(details.get("severity", "unknown")),
                str(details.get("priority", "unknown")),
                json.dumps(details.get("verified_impacts", []), allow_nan=False),
                json.dumps(details.get("requested_supplies", []), allow_nan=False),
                json.dumps(details.get("route_information", []), allow_nan=False),
                json.dumps(details.get("weight_information", {}), allow_nan=False),
                json.dumps(details.get("road_blockages", []), allow_nan=False),
                json.dumps(details.get("weather_observations", {}), allow_nan=False),
                int(is_demo),
            ),
        )
    return {"id": cursor.lastrowid, "incident_code": incident_code, "created_at": now}


def list_incidents(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return persisted incidents, newest first."""
    rows = connection.execute(
        """SELECT id, incident_code, disaster_type, location, affected_population, report_text, created_at,
              severity, priority, verified_impacts_json, requested_supplies_json,
              route_information_json, weight_information_json, road_blockages_json,
              weather_observations_json, is_demo
           FROM emergency_incidents ORDER BY created_at DESC, id DESC"""
    ).fetchall()
    return [
        {
            "id": row[0],
            "incident_code": row[1],
            "disaster_type": row[2],
            "location": row[3],
            "affected_population": row[4],
            "report_text": row[5],
            "created_at": row[6],
            "severity": row[7],
            "priority": row[8],
            "verified_impacts": json.loads(row[9]),
            "requested_supplies": json.loads(row[10]),
            "route_information": json.loads(row[11]),
            "weight_information": json.loads(row[12]),
            "road_blockages": json.loads(row[13]),
            "weather_observations": json.loads(row[14]),
            "is_demo": bool(row[15]),
        }
        for row in rows
    ]


def update_incident_analysis(
    connection: sqlite3.Connection,
    incident_id: int,
    analysis: dict[str, Any],
) -> None:
    """Persist validated agent severity, priority, and verified output details."""
    with connection:
        cursor = connection.execute(
            """UPDATE emergency_incidents
               SET severity = ?, priority = ?, verified_impacts_json = ?, requested_supplies_json = ?
               WHERE id = ?""",
            (
                str(analysis.get("severity", analysis.get("urgency", "unknown"))),
                str(analysis.get("priority", "unknown")),
                json.dumps(analysis.get("verified_impacts", []), allow_nan=False),
                json.dumps(analysis.get("estimated_supplies", []), allow_nan=False),
                incident_id,
            ),
        )
        if cursor.rowcount != 1:
            raise ValueError("Incident not found.")


def add_road_closure(
    connection: sqlite3.Connection,
    origin: str,
    destination: str,
    details: str,
    source: str,
    is_demo: bool = False,
) -> int:
    """Record an explicitly reported road closure."""
    with connection:
        cursor = connection.execute(
            """INSERT INTO known_road_closures
               (origin, destination, details, source, active, is_demo, created_at)
               VALUES (?, ?, ?, ?, 1, ?, ?)""",
            (origin.strip(), destination.strip(), details.strip(), source.strip(), int(is_demo), _utc_now()),
        )
    return int(cursor.lastrowid)


def list_road_closures(
    connection: sqlite3.Connection, active_only: bool = False
) -> list[dict[str, Any]]:
    """List reported road closures, distinguishing demo entries from operations data."""
    query = """SELECT id, origin, destination, details, source, active, is_demo, created_at
               FROM known_road_closures"""
    if active_only:
        query += " WHERE active = 1"
    query += " ORDER BY active DESC, created_at DESC, id DESC"
    rows = connection.execute(query).fetchall()
    return [
        {
            "id": row[0], "origin": row[1], "destination": row[2], "details": row[3],
            "source": row[4], "active": bool(row[5]), "is_demo": bool(row[6]), "created_at": row[7],
        }
        for row in rows
    ]


def set_road_closure_active(connection: sqlite3.Connection, closure_id: int, active: bool) -> None:
    """Activate or clear a reported closure; the source remains in the audit list."""
    with connection:
        cursor = connection.execute(
            "UPDATE known_road_closures SET active = ? WHERE id = ?",
            (int(active), closure_id),
        )
        if cursor.rowcount != 1:
            raise ValueError("Road closure not found.")


def create_supplier(
    connection: sqlite3.Connection,
    name: str,
    location: str,
    contact_name: str = "",
    email: str = "",
    phone: str = "",
    notes: str = "",
    is_demo: bool = False,
) -> int:
    """Register a supplier and return its database identifier."""
    with connection:
        cursor = connection.execute(
            """INSERT INTO suppliers
               (name, location, contact_name, email, phone, notes, is_demo, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (name.strip(), location.strip(), contact_name.strip(), email.strip(), phone.strip(), notes.strip(), int(is_demo), _utc_now()),
        )
    return int(cursor.lastrowid)


def list_suppliers(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    """List registered suppliers and inventory summaries."""
    rows = connection.execute(
        """SELECT s.id, s.name, s.location, s.contact_name, s.email, s.phone, s.notes, s.is_demo,
                  COUNT(i.id), COALESCE(SUM(i.quantity - i.allocated_quantity), 0)
           FROM suppliers AS s
           LEFT JOIN supplier_inventory AS i ON i.supplier_id = s.id
           GROUP BY s.id ORDER BY s.name, s.location"""
    ).fetchall()
    return [
        {
            "id": row[0], "name": row[1], "location": row[2], "contact_name": row[3],
            "email": row[4], "phone": row[5], "notes": row[6], "is_demo": bool(row[7]),
            "inventory_lines": row[8], "available_stock": row[9],
        }
        for row in rows
    ]


def update_supplier(
    connection: sqlite3.Connection,
    supplier_id: int,
    name: str,
    location: str,
    contact_name: str = "",
    email: str = "",
    phone: str = "",
    notes: str = "",
) -> None:
    """Update supplier contact and location details."""
    with connection:
        cursor = connection.execute(
            """UPDATE suppliers
               SET name = ?, location = ?, contact_name = ?, email = ?, phone = ?, notes = ?
               WHERE id = ?""",
            (name.strip(), location.strip(), contact_name.strip(), email.strip(), phone.strip(), notes.strip(), supplier_id),
        )
        if cursor.rowcount != 1:
            raise ValueError("Supplier not found.")
        connection.execute(
            "UPDATE supplier_inventory SET supplier_name = ? WHERE supplier_id = ?",
            (name.strip(), supplier_id),
        )


def delete_supplier(connection: sqlite3.Connection, supplier_id: int) -> None:
    """Delete a supplier only when it has no inventory rows."""
    with connection:
        inventory_count = connection.execute(
            "SELECT COUNT(*) FROM supplier_inventory WHERE supplier_id = ?", (supplier_id,)
        ).fetchone()[0]
        if inventory_count:
            raise ValueError("Remove or reassign this supplier's inventory before deleting the supplier.")
        cursor = connection.execute("DELETE FROM suppliers WHERE id = ?", (supplier_id,))
        if cursor.rowcount != 1:
            raise ValueError("Supplier not found.")


def create_relief_order(
    connection: sqlite3.Connection,
    incident_id: int,
    plan: dict[str, Any],
    is_demo: bool | None = None,
) -> int:
    """Persist a feasible plan and reserve its vehicles pending human approval."""
    if plan.get("plan_feasible") is not True:
        raise ValueError("An infeasible plan cannot become a relief order.")
    assignments = plan.get("vehicle_assignment")
    if not isinstance(assignments, list) or not assignments:
        raise ValueError("A feasible relief order requires at least one vehicle assignment.")
    if len({item.get("vehicle_id") for item in assignments if isinstance(item, dict)}) != len(assignments):
        raise ValueError("A vehicle cannot be assigned more than once to one order.")
    allocations = plan.get("supply_allocation", {}).get("allocations", [])
    if not isinstance(allocations, list) or not allocations:
        raise ValueError("A feasible relief order requires reserved supply allocations.")
    now = _utc_now()
    plan_json = json.dumps(plan, allow_nan=False)
    with connection:
        incident_row = connection.execute(
            "SELECT incident_code, is_demo FROM emergency_incidents WHERE id = ?", (incident_id,)
        ).fetchone()
        if incident_row is None:
            raise ValueError("Incident not found.")
        incident_code, incident_is_demo = incident_row
        if is_demo is None:
            is_demo = bool(incident_is_demo)
        for allocation in allocations:
            reservation_id = allocation.get("reservation_id")
            inventory_id = allocation.get("inventory_id")
            quantity = allocation.get("quantity")
            reservation = connection.execute(
                """SELECT quantity FROM inventory_allocations
                   WHERE id = ? AND inventory_id = ? AND incident_code = ? AND status = 'reserved'""",
                (reservation_id, inventory_id, incident_code),
            ).fetchone()
            if reservation is None or reservation[0] != quantity:
                raise ValueError("A feasible order requires matching active inventory reservations.")
        cursor = connection.execute(
            """INSERT INTO relief_orders (incident_id, status, plan_json, created_at, updated_at, is_demo)
               VALUES (?, 'pending', ?, ?, ?, ?)""",
            (incident_id, plan_json, now, now, int(is_demo)),
        )
        order_id = int(cursor.lastrowid)
        order_reference = f"RO-{order_id:05d}"
        for assignment in assignments:
            vehicle_id = assignment.get("vehicle_id") if isinstance(assignment, dict) else None
            if not isinstance(vehicle_id, str):
                raise ValueError("Relief plan contains an invalid vehicle assignment.")
            vehicle_update = connection.execute(
                """UPDATE vehicles SET current_assignment = ?, available = 0
                   WHERE vehicle_id = ? AND available = 1 AND current_assignment IS NULL""",
                (order_reference, vehicle_id),
            )
            if vehicle_update.rowcount != 1:
                raise ValueError(f"Vehicle {vehicle_id} is no longer available for assignment.")
        connection.execute(
            """INSERT INTO relief_order_events (order_id, from_status, to_status, actor, note, created_at)
               VALUES (?, NULL, 'pending', 'system', 'Plan created; awaiting human approval.', ?)""",
            (order_id, now),
        )
        for allocation in allocations:
            connection.execute(
                """UPDATE inventory_allocations SET order_id = ?
                   WHERE id = ? AND status = 'reserved'""",
                (order_id, allocation["reservation_id"]),
            )
    return order_id


def list_relief_orders(
    connection: sqlite3.Connection, status: str | None = None
) -> list[dict[str, Any]]:
    """Return relief orders with their incident code and parsed plan."""
    query = """SELECT o.id, o.incident_id, i.incident_code, o.status, o.plan_json,
                      o.created_at, o.updated_at, o.is_demo
               FROM relief_orders AS o
               JOIN emergency_incidents AS i ON i.id = o.incident_id"""
    parameters: tuple[Any, ...] = ()
    if status is not None:
        query += " WHERE o.status = ?"
        parameters = (status,)
    query += " ORDER BY o.created_at DESC, o.id DESC"
    rows = connection.execute(query, parameters).fetchall()
    return [
        {
            "id": row[0],
            "incident_id": row[1],
            "incident_code": row[2],
            "status": row[3],
            "plan": json.loads(row[4]),
            "created_at": row[5],
            "updated_at": row[6],
            "is_demo": bool(row[7]),
        }
        for row in rows
    ]


def update_pending_relief_order_plan(
    connection: sqlite3.Connection, order_id: int, plan: dict[str, Any]
) -> None:
    """Refresh a pending order's saved consolidated plan before approval."""
    plan_json = json.dumps(plan, allow_nan=False)
    with connection:
        cursor = connection.execute(
            "UPDATE relief_orders SET plan_json = ?, updated_at = ? WHERE id = ? AND status = 'pending'",
            (plan_json, _utc_now(), order_id),
        )
        if cursor.rowcount != 1:
            raise ValueError("Only a pending relief order can be updated.")


def transition_relief_order(
    connection: sqlite3.Connection,
    order_id: int,
    new_status: str,
    actor: str,
    note: str | None = None,
) -> None:
    """Record an operator-confirmed order transition with an audit event."""
    allowed = {"pending": "approved", "approved": "dispatched", "dispatched": "delivered"}
    if not actor.strip():
        raise ValueError("An operator name is required.")
    with connection:
        row = connection.execute(
            "SELECT status, plan_json FROM relief_orders WHERE id = ?", (order_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Relief order not found.")
        current_status = row[0]
        if allowed.get(current_status) != new_status:
            raise ValueError(f"Invalid order transition: {current_status} to {new_status}.")
        plan = json.loads(row[1])
        order_reference = f"RO-{order_id:05d}"
        if new_status == "approved":
            connection.execute(
                """INSERT INTO relief_order_approvals
                   (order_id, approved, operator, note, created_at)
                   VALUES (?, 1, ?, ?, ?)""",
                (order_id, actor.strip(), note, _utc_now()),
            )
        elif new_status == "dispatched":
            approved = connection.execute(
                "SELECT 1 FROM relief_order_approvals WHERE order_id = ? AND approved = 1",
                (order_id,),
            ).fetchone()
            if approved is None:
                raise ValueError("Human approval is required before dispatch.")
            allocations = plan.get("supply_allocation", {}).get("allocations", [])
            if not allocations:
                raise ValueError("The relief order has no reserved inventory to dispatch.")
            for allocation in allocations:
                reservation_id = allocation.get("reservation_id")
                inventory_id = allocation.get("inventory_id")
                quantity = allocation.get("quantity")
                if not isinstance(reservation_id, int) or not isinstance(inventory_id, int):
                    raise ValueError("The relief order is missing inventory reservation references.")
                stock_update = connection.execute(
                    """UPDATE supplier_inventory
                       SET quantity = quantity - ?, allocated_quantity = allocated_quantity - ?
                       WHERE id = ? AND quantity >= ? AND allocated_quantity >= ?""",
                    (quantity, quantity, inventory_id, quantity, quantity),
                )
                if stock_update.rowcount != 1:
                    raise ValueError("Reserved inventory changed before dispatch; verify stock and retry.")
                reservation_update = connection.execute(
                    """UPDATE inventory_allocations SET status = 'dispatched', order_id = ?
                       WHERE id = ? AND inventory_id = ? AND status = 'reserved' AND quantity = ?""",
                    (order_id, reservation_id, inventory_id, quantity),
                )
                if reservation_update.rowcount != 1:
                    raise ValueError("A stock reservation is no longer available for dispatch.")
            for assignment in plan.get("vehicle_assignment", []):
                vehicle_id = assignment.get("vehicle_id")
                vehicle_update = connection.execute(
                    """UPDATE vehicles SET available = 0
                       WHERE vehicle_id = ? AND current_assignment = ? AND available = 0""",
                    (vehicle_id, order_reference),
                )
                if vehicle_update.rowcount != 1:
                    raise ValueError(f"Vehicle {vehicle_id} is not reserved for this order.")
        elif new_status == "delivered":
            connection.execute(
                """UPDATE vehicles SET available = 1, current_assignment = NULL
                   WHERE current_assignment = ?""",
                (order_reference,),
            )
        now = _utc_now()
        connection.execute(
            "UPDATE relief_orders SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, now, order_id),
        )
        connection.execute(
            """INSERT INTO relief_order_events (order_id, from_status, to_status, actor, note, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (order_id, current_status, new_status, actor.strip(), note, now),
        )


def list_order_events(connection: sqlite3.Connection, order_id: int) -> list[dict[str, Any]]:
    """Return an order's human/system status history."""
    rows = connection.execute(
        """SELECT from_status, to_status, actor, note, created_at
           FROM relief_order_events WHERE order_id = ? ORDER BY id""",
        (order_id,),
    ).fetchall()
    return [
        {"from_status": row[0], "to_status": row[1], "actor": row[2], "note": row[3], "created_at": row[4]}
        for row in rows
    ]


def release_inventory_reservations(
    connection: sqlite3.Connection, allocations: list[dict[str, Any]]
) -> int:
    """Release reservations for a plan that could not be made fully feasible."""
    released = 0
    with connection:
        for allocation in allocations:
            reservation_id = allocation.get("reservation_id")
            inventory_id = allocation.get("inventory_id")
            quantity = allocation.get("quantity")
            if not isinstance(reservation_id, int) or not isinstance(inventory_id, int):
                continue
            row = connection.execute(
                """SELECT quantity FROM inventory_allocations
                   WHERE id = ? AND inventory_id = ? AND status = 'reserved'""",
                (reservation_id, inventory_id),
            ).fetchone()
            if row is None:
                continue
            reserved_quantity = row[0]
            if quantity != reserved_quantity:
                raise ValueError("Reservation quantity does not match the allocation record.")
            stock_update = connection.execute(
                """UPDATE supplier_inventory SET allocated_quantity = allocated_quantity - ?
                   WHERE id = ? AND allocated_quantity >= ?""",
                (reserved_quantity, inventory_id, reserved_quantity),
            )
            if stock_update.rowcount != 1:
                raise ValueError("Could not release the stock reservation safely.")
            connection.execute(
                "UPDATE inventory_allocations SET status = 'released' WHERE id = ?",
                (reservation_id,),
            )
            released += 1
    return released


def log_agent_execution(
    connection: sqlite3.Connection,
    run_id: str,
    incident_code: str | None,
    sequence: int,
    record: dict[str, Any],
) -> None:
    """Persist one completed or failed agent execution with input and output."""
    error = record.get("result", {}).get("error", {})
    incident = connection.execute(
        "SELECT is_demo FROM emergency_incidents WHERE incident_code = ?",
        (incident_code,),
    ).fetchone() if incident_code else None
    is_demo = int(bool(incident[0])) if incident else 0
    with connection:
        connection.execute(
            """INSERT INTO agent_executions
               (run_id, incident_code, sequence, agent_name, status, input_json, output_json,
                started_at, completed_at, duration_ms, error_message, is_demo)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id,
                incident_code,
                sequence,
                record.get("agent", "unknown"),
                record.get("status", "failed"),
                json.dumps(record.get("input", {}), allow_nan=False, default=str),
                json.dumps(record.get("result", {}), allow_nan=False, default=str),
                record.get("started_at", _utc_now()),
                record.get("completed_at", _utc_now()),
                float(record.get("duration_ms", 0)),
                error.get("message") if isinstance(error, dict) else None,
                is_demo,
            ),
        )


def list_agent_executions(
    connection: sqlite3.Connection, run_id: str | None = None, limit: int = 200
) -> list[dict[str, Any]]:
    """Return recent persisted agent execution inputs, outputs, and timings."""
    query = """SELECT id, run_id, incident_code, sequence, agent_name, status,
                      input_json, output_json, started_at, completed_at, duration_ms, error_message
               FROM agent_executions"""
    parameters: tuple[Any, ...]
    if run_id is None:
        query += " ORDER BY id DESC LIMIT ?"
        parameters = (limit,)
    else:
        query += " WHERE run_id = ? ORDER BY sequence"
        parameters = (run_id,)
    rows = connection.execute(query, parameters).fetchall()
    return [
        {
            "id": row[0], "run_id": row[1], "incident_code": row[2], "sequence": row[3],
            "agent": row[4], "status": row[5], "input": json.loads(row[6]),
            "output": json.loads(row[7]), "started_at": row[8], "completed_at": row[9],
            "duration_ms": row[10], "error_message": row[11],
        }
        for row in rows
    ]


def write_system_log(
    connection: sqlite3.Connection,
    level: str,
    source: str,
    message: str,
    incident_code: str | None = None,
) -> None:
    """Write a concise application event without storing environment secrets."""
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key:
        message = message.replace(api_key, "[redacted]")
    safe_message = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[redacted]", message)[:2000]
    with connection:
        connection.execute(
            """INSERT INTO system_logs (level, source, message, incident_code, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (level.upper(), source, safe_message, incident_code, _utc_now()),
        )


def list_system_logs(connection: sqlite3.Connection, limit: int = 200) -> list[dict[str, Any]]:
    """Return recent application and agent errors."""
    rows = connection.execute(
        """SELECT id, level, source, message, incident_code, created_at
           FROM system_logs ORDER BY id DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [
        {"id": row[0], "level": row[1], "source": row[2], "message": row[3], "incident_code": row[4], "created_at": row[5]}
        for row in rows
    ]


def list_inventory(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return supplier inventory rows in deterministic order."""
    rows = connection.execute(
          """SELECT i.id, COALESCE(s.name, i.supplier_name), i.item, i.quantity, i.unit, i.location,
                        i.allocated_quantity, i.quantity - i.allocated_quantity, i.supplier_id, i.is_demo
              FROM supplier_inventory AS i
              LEFT JOIN suppliers AS s ON s.id = i.supplier_id
              ORDER BY i.item, i.supplier_name, i.id"""
    ).fetchall()
    return [
        {
            "id": row[0], "supplier": row[1], "item": row[2], "quantity": row[3],
            "unit": row[4], "location": row[5], "allocated_quantity": row[6],
            "available_quantity": row[7], "supplier_id": row[8], "is_demo": bool(row[9]),
        }
        for row in rows
    ]


def add_inventory_item(
    connection: sqlite3.Connection,
    supplier_name: str,
    item: str,
    quantity: float,
    unit: str,
    location: str,
    supplier_id: int | None = None,
    is_demo: bool = False,
) -> None:
    """Add a supplier inventory row."""
    with connection:
        if supplier_id is None:
            supplier = connection.execute(
                "SELECT id FROM suppliers WHERE name = ? AND location = ?",
                (supplier_name.strip(), location.strip()),
            ).fetchone()
            if supplier is None:
                cursor = connection.execute(
                    """INSERT INTO suppliers (name, location, created_at, is_demo)
                       VALUES (?, ?, ?, ?)""",
                    (supplier_name.strip(), location.strip(), _utc_now(), int(is_demo)),
                )
                supplier_id = int(cursor.lastrowid)
            else:
                supplier_id = int(supplier[0])
        connection.execute(
            """INSERT INTO supplier_inventory
               (supplier_name, item, quantity, unit, location, supplier_id, is_demo)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (supplier_name.strip(), item.strip(), quantity, unit.strip(), location.strip(), supplier_id, int(is_demo)),
        )


def update_inventory_quantity(
    connection: sqlite3.Connection, inventory_id: int, quantity: float
) -> None:
    """Replace a supplier inventory row's reported on-hand quantity."""
    with connection:
        cursor = connection.execute(
            """UPDATE supplier_inventory SET quantity = ?
               WHERE id = ? AND quantity >= allocated_quantity""",
            (quantity, inventory_id),
        )
        if cursor.rowcount != 1:
            raise ValueError("Inventory item not found.")


def delete_inventory_item(connection: sqlite3.Connection, inventory_id: int) -> None:
    """Delete an inventory row unless allocation history references it."""
    with connection:
        history = connection.execute(
            "SELECT COUNT(*) FROM inventory_allocations WHERE inventory_id = ?", (inventory_id,)
        ).fetchone()[0]
        if history:
            raise ValueError("Inventory with allocation history cannot be deleted; set its quantity to zero instead.")
        cursor = connection.execute("DELETE FROM supplier_inventory WHERE id = ?", (inventory_id,))
        if cursor.rowcount != 1:
            raise ValueError("Inventory item not found.")


def list_vehicles(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return the vehicle fleet in deterministic order."""
    rows = connection.execute(
        """SELECT id, vehicle_id, vehicle_type, capacity_kg, available, location,
              current_assignment, is_demo
           FROM vehicles ORDER BY vehicle_id"""
    ).fetchall()
    return [
        {
            "id": row[0],
            "vehicle_id": row[1],
            "vehicle_type": row[2],
            "capacity_kg": row[3],
            "available": bool(row[4]),
            "location": row[5],
            "current_assignment": row[6],
            "is_demo": bool(row[7]),
        }
        for row in rows
    ]


def add_vehicle(
    connection: sqlite3.Connection,
    vehicle_id: str,
    vehicle_type: str,
    capacity_kg: float,
    location: str,
    is_demo: bool = False,
) -> None:
    """Add a vehicle as available in the fleet."""
    with connection:
        connection.execute(
            """INSERT INTO vehicles
               (vehicle_id, vehicle_type, capacity_kg, available, location, is_demo)
               VALUES (?, ?, ?, 1, ?, ?)""",
            (vehicle_id, vehicle_type, capacity_kg, location, int(is_demo)),
        )


def update_vehicle(
    connection: sqlite3.Connection,
    vehicle_id: str,
    vehicle_type: str,
    capacity_kg: float,
    location: str,
) -> None:
    """Update vehicle specifications without changing its assignment state."""
    with connection:
        cursor = connection.execute(
            """UPDATE vehicles SET vehicle_type = ?, capacity_kg = ?, location = ?
               WHERE vehicle_id = ?""",
            (vehicle_type.strip(), capacity_kg, location.strip(), vehicle_id),
        )
        if cursor.rowcount != 1:
            raise ValueError("Vehicle not found.")


def delete_vehicle(connection: sqlite3.Connection, vehicle_id: str) -> None:
    """Delete an unassigned vehicle."""
    with connection:
        row = connection.execute(
            "SELECT current_assignment FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Vehicle not found.")
        if row[0] is not None:
            raise ValueError("An assigned vehicle cannot be deleted.")
        connection.execute("DELETE FROM vehicles WHERE vehicle_id = ?", (vehicle_id,))


def set_vehicle_availability(
    connection: sqlite3.Connection, vehicle_id: str, available: bool
) -> None:
    """Set a vehicle's explicitly reported availability."""
    with connection:
        row = connection.execute(
            "SELECT current_assignment FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Vehicle not found.")
        if available and row[0] is not None:
            raise ValueError("An assigned vehicle cannot be marked available.")
        cursor = connection.execute(
            "UPDATE vehicles SET available = ? WHERE vehicle_id = ?",
            (int(available), vehicle_id),
        )
        if cursor.rowcount != 1:
            raise ValueError("Vehicle not found.")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
