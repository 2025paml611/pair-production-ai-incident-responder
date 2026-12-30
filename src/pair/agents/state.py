from __future__ import annotations

from typing import Any, TypedDict


class IncidentState(TypedDict, total=False):
    """Typed LangGraph state for the PAIR incident investigation workflow."""

    incident_id: str
    service: str
    version: str | None
    environment: str
    severity: str
    timestamp: str
    symptoms: list[str]
    status: str

    verification_attempts: int
    max_verification_attempts: int
    hypothesis_verified: bool
    deadline_ts: float

    evidence_ids: list[str]
    logs: list[dict[str, Any]]
    metrics: list[dict[str, Any]]
    deploys: list[dict[str, Any]]
    rag_chunks: list[dict[str, Any]]
    db_findings: dict[str, Any] | None

    hypothesis: str
    diagnosis: dict[str, Any]
    approval_id: str | None
    approval_decision: str | None
    remediation_result: dict[str, Any] | None
    postmortem: dict[str, Any] | None
    timeline: list[str]
    error: str | None
