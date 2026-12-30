from __future__ import annotations

from collections.abc import Iterable

from pair.config.schemas import DiagnosisResult, IncidentAlert
from pair.guardrails.injection import scan_and_neutralize
from pair.guardrails.masking import redact_secrets

ALLOWED_MCP_TOOLS: frozenset[str] = frozenset(
    {
        "fetch_logs",
        "query_metrics",
        "get_service_health",
        "list_deploys",
        "rollback",
    }
)


def validate_alert_input(
    alert: IncidentAlert,
    allowed_services: Iterable[str],
) -> tuple[IncidentAlert, list[str]]:
    """Screen incoming alert against service allow-list and injection patterns."""
    allowed = set(allowed_services)
    if allowed and alert.service not in allowed:
        raise ValueError(f"Service '{alert.service}' is not in the configured allow-list.")

    flags: list[str] = []
    sanitized_symptoms: list[str] = []
    for symptom in alert.symptoms:
        scan = scan_and_neutralize(redact_secrets(symptom))
        flags.extend(scan.matched_rules)
        sanitized_symptoms.append(scan.sanitized_text)

    sanitized_alert = alert.model_copy(update={"symptoms": sanitized_symptoms})
    return sanitized_alert, flags


def validate_tool_call(tool_name: str, allowed_tools: Iterable[str] = ALLOWED_MCP_TOOLS) -> None:
    """Enforce strict tool allow-list; raises PermissionError for unlisted tools."""
    if tool_name not in set(allowed_tools):
        raise PermissionError(f"Tool '{tool_name}' is not in the allowed tool list.")


def validate_diagnosis_output(
    diagnosis: DiagnosisResult,
    known_evidence_ids: Iterable[str],
) -> DiagnosisResult:
    """Validate output citations exist in collected evidence and mask any secrets."""
    known = set(known_evidence_ids)
    if diagnosis.status == "DIAGNOSIS_READY":
        if not diagnosis.citations:
            raise ValueError("DIAGNOSIS_READY requires at least one evidence citation.")
        missing = [c.source_id for c in diagnosis.citations if c.source_id not in known]
        if missing:
            raise ValueError(f"Fabricated or unknown evidence citation IDs: {missing}")

    return diagnosis.model_copy(update={"root_cause": redact_secrets(diagnosis.root_cause)})
