"""Gemini-assisted incident assessment and relief-need estimation."""

from __future__ import annotations

import json
import math
import os
from typing import Any

from google import genai
from google.genai import types


class EmergencyAgent:
    """Interpret a structured emergency report without asserting unknown facts."""

    def __init__(self, client: Any | None = None, model: str | None = None) -> None:
        self.client = client
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    def analyze(self, report: dict[str, Any]) -> dict[str, Any]:
        """Return validated population, urgency, and estimated supply needs."""
        if not isinstance(report, dict):
            return self._error("invalid_input", "Report must be a JSON object.")

        report_text = report.get("report_text")
        if not isinstance(report_text, str) or not report_text.strip():
            return self._error("insufficient_data", "A non-empty report_text is required.")

        known_population = report.get("affected_population_count")
        if known_population is not None and (
            isinstance(known_population, bool)
            or not isinstance(known_population, int)
            or known_population < 0
        ):
            return self._error(
                "invalid_input", "affected_population_count must be a non-negative integer or null."
            )

        requested_supplies = report.get("requested_supplies")
        if requested_supplies is not None:
            if not isinstance(requested_supplies, list):
                return self._error("invalid_input", "requested_supplies must be a list.")
            normalized_requests = []
            for requirement in requested_supplies:
                if not isinstance(requirement, dict):
                    return self._error("invalid_input", "Each requested supply must be an object.")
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
                        "invalid_input", "Requested supplies need item, unit, and finite non-negative quantity."
                    )
                normalized_requests.append(
                    {
                        "item": item.strip(),
                        "quantity": quantity,
                        "unit": unit.strip(),
                        "basis": "Operator-provided requirement",
                    }
                )
            requested_supplies = normalized_requests or None

        client = self.client
        if client is None:
            api_key = os.getenv("GEMINI_API_KEY")
            if not api_key:
                return self._error("missing_api_key", "GEMINI_API_KEY is not configured.")
            try:
                client = genai.Client(
                    api_key=api_key,
                    http_options=types.HttpOptions(timeout=10_000),
                )
            except Exception as exc:
                return self._error("client_error", str(exc))

        prompt = {
            "task": "Assess this emergency report and estimate relief requirements.",
            "rules": [
                "Return JSON only using the requested fields.",
                "Do not claim inventory, routes, weather, or other facts not in the report.",
                "Use null for an affected population count that cannot be supported.",
                "Only estimate supplies with an explicit quantity, unit, and basis.",
                "List assumptions and report evidence separately; label all quantities as estimates.",
            ],
            "response_schema": {
                "affected_population_count": "integer or null",
                "severity": "critical | high | moderate | low | unknown",
                "priority": "critical | high | standard | low | unknown",
                "reasoning": "string",
                "recommendations": ["string"],
                "estimated_supplies": [
                    {"item": "string", "quantity": "number", "unit": "string", "basis": "string"}
                ],
                "assumptions": ["string"],
                "evidence": ["string"],
            },
            "known_affected_population_count": known_population,
            "operator_requested_supplies": requested_supplies,
            "report": report,
        }

        try:
            response = client.models.generate_content(
                model=self.model,
                contents=json.dumps(prompt),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", temperature=0.1
                ),
            )
            raw_text = getattr(response, "text", None)
            if not isinstance(raw_text, str) or not raw_text.strip():
                return self._error("empty_model_response", "Gemini returned no structured response.")
            result = json.loads(raw_text)
            return self._validate_result(result, known_population, report, requested_supplies)
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            return self._error("invalid_model_response", str(exc))
        except Exception as exc:
            return self._error("model_request_failed", str(exc))

    @staticmethod
    def _validate_result(
        result: Any,
        known_population: int | None,
        report: dict[str, Any],
        requested_supplies: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(result, dict):
            return EmergencyAgent._error("invalid_model_response", "Gemini response must be a JSON object.")

        urgency = result.get("urgency", result.get("severity", "unknown"))
        if urgency not in {"critical", "high", "moderate", "low", "unknown"}:
            return EmergencyAgent._error("invalid_model_response", "Gemini returned an unsupported urgency.")
        severity = result.get("severity", urgency)
        if severity not in {"critical", "high", "moderate", "low", "unknown"}:
            return EmergencyAgent._error("invalid_model_response", "Gemini returned an unsupported severity.")
        priority = result.get("priority", "unknown")
        if priority not in {"critical", "high", "standard", "low", "unknown"}:
            return EmergencyAgent._error("invalid_model_response", "Gemini returned an unsupported priority.")

        population = result.get("affected_population_count")
        if population is not None and (
            isinstance(population, bool) or not isinstance(population, int) or population < 0
        ):
            return EmergencyAgent._error(
                "invalid_model_response", "Gemini returned an invalid affected population count."
            )
        if known_population is not None:
            population = known_population
            population_source = "provided"
        else:
            population_source = "estimate" if population is not None else "unknown"

        supplies = result.get("estimated_supplies", [])
        if not isinstance(supplies, list):
            return EmergencyAgent._error("invalid_model_response", "estimated_supplies must be a list.")
        checked_supplies: list[dict[str, Any]] = []
        for supply in supplies:
            if not isinstance(supply, dict):
                return EmergencyAgent._error("invalid_model_response", "Each estimated supply must be an object.")
            item, unit, quantity, basis = (
                supply.get("item"), supply.get("unit"), supply.get("quantity"), supply.get("basis")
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
                or not isinstance(basis, str)
                or not basis.strip()
            ):
                return EmergencyAgent._error(
                    "invalid_model_response", "Supply estimates require item, non-negative quantity, unit, and basis."
                )
            checked_supplies.append(
                {"item": item.strip(), "quantity": quantity, "unit": unit.strip(), "basis": basis.strip()}
            )

        assumptions = result.get("assumptions", [])
        evidence = result.get("evidence", [])
        recommendations = result.get("recommendations", [])
        if not all(
            isinstance(value, list) and all(isinstance(item, str) for item in value)
            for value in (assumptions, evidence, recommendations)
        ):
            return EmergencyAgent._error(
                "invalid_model_response", "assumptions, evidence, and recommendations must be lists of strings."
            )
        reasoning = result.get("reasoning", "")
        if not isinstance(reasoning, str):
            return EmergencyAgent._error("invalid_model_response", "reasoning must be a string.")
        verified_impacts = report.get("verified_impacts", [])
        if not isinstance(verified_impacts, list) or not all(isinstance(item, str) for item in verified_impacts):
            return EmergencyAgent._error("invalid_input", "verified_impacts must be a list of strings.")

        return {
            "status": "analyzed",
            "incident_id": report.get("incident_id"),
            "disaster_type": report.get("disaster_type", "unknown"),
            "affected_population": {"count": population, "source": population_source},
            "urgency": urgency,
            "severity": severity,
            "priority": priority,
            "verified_impacts": verified_impacts,
            "weather_observations": report.get("weather_observations", {"status": "unknown", "conditions": None}),
            "reasoning": reasoning,
            "recommendations": recommendations,
            "estimated_supplies": requested_supplies or checked_supplies,
            "ai_estimated_supplies": checked_supplies,
            "supply_requirement_source": "operator" if requested_supplies else "gemini_estimate",
            "assumptions": assumptions,
            "evidence": evidence,
            "inventory_checked": False,
        }

    @staticmethod
    def _error(code: str, message: str) -> dict[str, Any]:
        return {"status": "error", "error": {"code": code, "message": message}}
