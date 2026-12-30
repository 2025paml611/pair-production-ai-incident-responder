from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def _validate_iso8601(value: str) -> str:
    """Validate that a string is a valid ISO-8601 timestamp."""
    normalized = value.replace("Z", "+00:00")
    datetime.fromisoformat(normalized)
    return value


class IncidentAlert(BaseModel):
    """Structured incoming production incident alert."""

    incident_id: str = Field(min_length=1, max_length=64)
    service: str = Field(min_length=1, max_length=64)
    environment: str = Field(default="production", min_length=1, max_length=32)
    severity: Literal["critical", "high", "medium", "low"]
    timestamp: str
    version: str | None = Field(default=None, max_length=64)
    symptoms: list[str] = Field(min_length=1)

    @field_validator("timestamp")
    @classmethod
    def check_timestamp(cls, value: str) -> str:
        return _validate_iso8601(value)


class LogEntry(BaseModel):
    """Simulated service log entry."""

    log_id: str = Field(min_length=1)
    timestamp: str
    service: str = Field(min_length=1)
    level: Literal["DEBUG", "INFO", "WARN", "ERROR", "CRITICAL"]
    message: str
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp")
    @classmethod
    def check_timestamp(cls, value: str) -> str:
        return _validate_iso8601(value)


class MetricPoint(BaseModel):
    """Single time-series metric observation."""

    metric_id: str = Field(min_length=1)
    timestamp: str
    value: float

    @field_validator("timestamp")
    @classmethod
    def check_timestamp(cls, value: str) -> str:
        return _validate_iso8601(value)


class ServiceHealth(BaseModel):
    """Simulated service health status."""

    service: str = Field(min_length=1)
    status: Literal["healthy", "degraded", "down"]
    checks: dict[str, Any] = Field(default_factory=dict)


class DeployRecord(BaseModel):
    """Simulated deployment record."""

    service: str = Field(min_length=1)
    version: str = Field(min_length=1)
    timestamp: str
    commit: str = Field(min_length=1)
    status: Literal["active", "rolled_back", "failed"]

    @field_validator("timestamp")
    @classmethod
    def check_timestamp(cls, value: str) -> str:
        return _validate_iso8601(value)


class Citation(BaseModel):
    """Traceable evidence or knowledge-base citation."""

    source_id: str = Field(min_length=1)
    source_type: Literal["log", "metric", "deploy", "runbook", "postmortem", "service_ownership"]
    file_path: str | None = None
    source_version: str | None = None
    is_historical: bool = False
    section: str | None = None


class DiagnosisResult(BaseModel):
    """Structured root-cause diagnosis and recommendation."""

    incident_id: str = Field(min_length=1)
    status: Literal["DIAGNOSIS_READY", "INSUFFICIENT_EVIDENCE"]
    root_cause: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    recommended_action: Literal["no_action", "escalate_to_human", "rollback"]
    target_version: str | None = None
    citations: list[Citation] = Field(default_factory=list)


class ApprovalRecord(BaseModel):
    """Deterministic human-in-the-loop approval record."""

    approval_id: str = Field(min_length=1)
    incident_id: str = Field(min_length=1)
    service: str = Field(min_length=1)
    target_version: str = Field(min_length=1)
    approved_action: Literal["rollback"] = "rollback"
    approver_identity: str = Field(min_length=1)
    decision: Literal["APPROVED", "REJECTED"]
    approval_timestamp: str
    expiry_timestamp: str
    consumed: int = Field(default=0, ge=0, le=1)

    @field_validator("approval_timestamp", "expiry_timestamp")
    @classmethod
    def check_timestamps(cls, value: str) -> str:
        return _validate_iso8601(value)


class PostmortemReport(BaseModel):
    """Structured draft incident postmortem."""

    incident_id: str = Field(min_length=1)
    service: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    timeline: list[str] = Field(default_factory=list)
    root_cause: str = Field(min_length=1)
    remediation_outcome: str = Field(min_length=1)
    citations: list[Citation] = Field(default_factory=list)
    action_items: list[str] = Field(default_factory=list)


class AuditLogEntry(BaseModel):
    """Append-only masked audit log entry."""

    event_id: str = Field(min_length=1)
    timestamp: str
    incident_id: str | None = None
    actor: str = Field(min_length=1)
    action: str = Field(min_length=1)
    status: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp")
    @classmethod
    def check_timestamp(cls, value: str) -> str:
        return _validate_iso8601(value)
