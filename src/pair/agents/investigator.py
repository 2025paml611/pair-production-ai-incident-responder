from __future__ import annotations

from typing import Any

from pair.config.schemas import Citation, DiagnosisResult
from pair.guardrails.validators import validate_diagnosis_output


def needs_db_specialist(symptoms: list[str], logs: list[dict[str, Any]]) -> bool:
    """Return True deterministically when database symptoms appear in symptoms or logs."""
    db_keywords = ("deadlock", "connection_pool", "pool", "slow_query", "latency_db", "psycopg2")
    combined = " ".join(symptoms + [str(log.get("message", "")) for log in logs]).lower()
    return any(kw in combined for kw in db_keywords)


def synthesize_hypothesis(
    service: str,
    symptoms: list[str],
    logs: list[dict[str, Any]],
    deploys: list[dict[str, Any]],
    db_findings: dict[str, Any] | None,
) -> tuple[str, float, str, str | None]:
    """Synthesize a grounded root-cause hypothesis and recommended action."""
    if db_findings and db_findings.get("likely_root_cause"):
        return (
            str(db_findings["likely_root_cause"]),
            float(db_findings.get("confidence", 0.85)),
            "escalate_to_human",
            None,
        )

    log_text = " ".join(str(log.get("message", "")) for log in logs).lower()
    sym_text = " ".join(symptoms).lower()
    combined = f"{sym_text} {log_text}"

    if ("500" in combined or "config" in combined) and deploys:
        prev_ver = deploys[0].get("previous_version")
        if prev_ver:
            return (
                f"Recent deployment of {service} introduced HTTP 500 / configuration regression.",
                0.88,
                "rollback",
                str(prev_ver),
            )

    if "oom" in combined or "memory" in combined:
        return (
            "Memory leak / OOMKill triggered by recent workload or config.",
            0.82,
            "escalate_to_human",
            None,
        )
    if "disk" in combined:
        return (
            "Disk space exhaustion from unrotated application logs.",
            0.84,
            "escalate_to_human",
            None,
        )
    if "tls" in combined or "certificate" in combined or "expired" in combined:
        return (
            "Expired TLS certificate or authentication token failure.",
            0.85,
            "escalate_to_human",
            None,
        )
    if "timeout" in combined:
        return ("Downstream third-party API timeout cascade.", 0.78, "escalate_to_human", None)

    return ("Insufficient telemetry to determine a single root cause.", 0.3, "no_action", None)


def verify_hypothesis(
    hypothesis: str,
    evidence_ids: list[str],
    confidence: float,
) -> bool:
    """Verify that the hypothesis has traceable evidence and sufficient confidence."""
    return bool(evidence_ids) and confidence >= 0.6 and "insufficient" not in hypothesis.lower()


def build_diagnosis(
    incident_id: str,
    hypothesis: str,
    verified: bool,
    confidence: float,
    recommended_action: str,
    target_version: str | None,
    evidence_ids: list[str],
) -> DiagnosisResult:
    """Build and validate a DiagnosisResult with output guardrails."""
    if not verified:
        return DiagnosisResult(
            incident_id=incident_id,
            status="INSUFFICIENT_EVIDENCE",
            root_cause="INSUFFICIENT_EVIDENCE: unable to verify root cause within 3 attempts.",
            confidence=confidence,
            recommended_action="escalate_to_human",
            target_version=None,
            citations=[],
        )

    citations = [Citation(source_id=eid, source_type="log") for eid in evidence_ids[:5]]
    action = (
        recommended_action
        if recommended_action in {"no_action", "escalate_to_human", "rollback"}
        else "escalate_to_human"
    )
    diag = DiagnosisResult(
        incident_id=incident_id,
        status="DIAGNOSIS_READY",
        root_cause=hypothesis,
        confidence=confidence,
        recommended_action=action,  # type: ignore[arg-type]
        target_version=target_version,
        citations=citations,
    )
    return validate_diagnosis_output(diag, known_evidence_ids=evidence_ids)
