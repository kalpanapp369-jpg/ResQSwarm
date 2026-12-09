"""Deterministic emergency supply allocation against SQLite inventory."""

from __future__ import annotations

import math
import sqlite3
from typing import Any


class SupplyAgent:
    """Allocate available inventory and report unfilled quantities."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def allocate(self, request: dict[str, Any]) -> dict[str, Any]:
        """Allocate request requirements, decrementing stock transactionally.

        Expected input: ``{"incident_id": ..., "requirements": [{"item": str,
        "quantity": number, "unit": str}]}``.
        """
        if not isinstance(request, dict):
            return self._error("invalid_input", "Request must be a JSON object.")
        requirements = request.get("requirements")
        if not isinstance(requirements, list) or not requirements:
            return self._error("insufficient_data", "A non-empty requirements list is required.")

        normalized: list[dict[str, Any]] = []
        for requirement in requirements:
            if not isinstance(requirement, dict):
                return self._error("invalid_input", "Each requirement must be an object.")
            item, unit, quantity = (
                requirement.get("item"), requirement.get("unit"), requirement.get("quantity")
            )
            if (
                not isinstance(item, str)
                or not item.strip()
                or not isinstance(unit, str)
                or not unit.strip()
                or isinstance(quantity, bool)
                or not isinstance(quantity, (int, float))
                or (isinstance(quantity, float) and not math.isfinite(quantity))
                or quantity < 0
            ):
                return self._error(
                    "invalid_input", "Requirements need item, unit, and a finite non-negative quantity."
                )
            normalized.append({"item": item.strip(), "unit": unit.strip(), "quantity": float(quantity)})

        allocations: list[dict[str, Any]] = []
        shortages: list[dict[str, Any]] = []
        try:
            with self.connection:
                incident_code = str(request.get("incident_id") or "unassigned")
                incident = self.connection.execute(
                    "SELECT is_demo FROM emergency_incidents WHERE incident_code = ?",
                    (incident_code,),
                ).fetchone()
                is_demo = int(bool(incident[0])) if incident else 0
                for requirement in normalized:
                    remaining = requirement["quantity"]
                    cursor = self.connection.execute(
                                                """SELECT id, supplier_name, quantity - allocated_quantity, unit, location
                           FROM supplier_inventory
                           WHERE LOWER(TRIM(item)) = LOWER(?)
                             AND LOWER(TRIM(unit)) = LOWER(?)
                                                         AND quantity - allocated_quantity > 0
                           ORDER BY supplier_name, id""",
                        (requirement["item"], requirement["unit"]),
                    )
                    rows = cursor.fetchall()
                    for row in rows:
                        if remaining <= 0:
                            break
                        stock = row[2]
                        if (
                            isinstance(stock, bool)
                            or not isinstance(stock, (int, float))
                            or (isinstance(stock, float) and not math.isfinite(stock))
                            or stock < 0
                            or not isinstance(row[1], str)
                            or (row[4] is not None and not isinstance(row[4], str))
                        ):
                            raise sqlite3.DatabaseError("Inventory contains an invalid row.")
                        allocated = min(remaining, stock)
                        if allocated <= 0:
                            continue
                        updated = self.connection.execute(
                            """UPDATE supplier_inventory SET allocated_quantity = allocated_quantity + ?
                               WHERE id = ? AND quantity - allocated_quantity >= ?""",
                            (allocated, row[0], allocated),
                        )
                        if updated.rowcount != 1:
                            continue
                        reservation = self.connection.execute(
                            """INSERT INTO inventory_allocations
                                         (inventory_id, incident_code, quantity, status, is_demo, created_at)
                                         VALUES (?, ?, ?, 'reserved', ?, datetime('now'))""",
                                     (row[0], incident_code, allocated, is_demo),
                        )
                        allocations.append(
                            {
                                "reservation_id": reservation.lastrowid,
                                "inventory_id": row[0],
                                "item": requirement["item"],
                                "quantity": allocated,
                                "unit": requirement["unit"],
                                "supplier": row[1],
                                "supplier_location": row[4],
                                "available_quantity_before": stock,
                                "available_quantity_after": max(0.0, stock - allocated),
                            }
                        )
                        remaining = max(0.0, remaining - allocated)
                    if remaining > 1e-9:
                        shortages.append(
                            {
                                "item": requirement["item"],
                                "quantity": remaining,
                                "unit": requirement["unit"],
                            }
                        )
        except sqlite3.Error as exc:
            return self._error("database_error", str(exc))

        remaining_inventory = [
            {"item": row[0], "unit": row[1], "available_quantity": row[2]}
            for row in self.connection.execute(
                """SELECT item, unit, SUM(quantity - allocated_quantity)
                   FROM supplier_inventory GROUP BY LOWER(item), LOWER(unit), item, unit
                   ORDER BY item, unit"""
            ).fetchall()
        ]

        return {
            "status": "allocated" if not shortages else ("partially_allocated" if allocations else "unavailable"),
            "incident_id": request.get("incident_id"),
            "allocations": allocations,
            "selected_suppliers": sorted({row["supplier"] for row in allocations}),
            "remaining_inventory": remaining_inventory,
            "shortages": shortages,
            "delivery_status": "not_dispatched",
        }

    @staticmethod
    def _error(code: str, message: str) -> dict[str, Any]:
        return {"status": "error", "error": {"code": code, "message": message}}
