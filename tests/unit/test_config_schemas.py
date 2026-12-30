from pathlib import Path

import pytest
from pydantic import ValidationError

from pair.config.database import get_connection, init_database
from pair.config.schemas import ApprovalRecord, IncidentAlert
from pair.config.settings import load_settings


def test_load_settings_reads_services_yaml() -> None:
    """Verify settings load allowed services, demo operators, and thresholds."""
    settings = load_settings()
    assert "orders-service" in settings.allowed_services
    assert "demo-oncall-1" in settings.authorized_demo_operators
    assert settings.max_verification_attempts == 3
    assert settings.max_log_fetch_limit == 500
    assert settings.investigation_proposal_timeout_seconds == 180


def test_incident_alert_rejects_invalid_timestamp_and_empty_symptoms() -> None:
    """Verify IncidentAlert enforces ISO-8601 timestamps and non-empty symptoms."""
    with pytest.raises(ValidationError):
        IncidentAlert(
            incident_id="INC-001",
            service="orders-service",
            severity="high",
            timestamp="not-a-timestamp",
            symptoms=["HTTP 500"],
        )

    with pytest.raises(ValidationError):
        IncidentAlert(
            incident_id="INC-001",
            service="orders-service",
            severity="high",
            timestamp="2026-12-30T10:00:00Z",
            symptoms=[],
        )


def test_approval_record_rejects_empty_identity() -> None:
    """Verify ApprovalRecord requires non-empty approver_identity."""
    with pytest.raises(ValidationError):
        ApprovalRecord(
            approval_id="app-1",
            incident_id="INC-001",
            service="orders-service",
            target_version="1.0.0",
            approver_identity="",
            decision="APPROVED",
            approval_timestamp="2026-12-30T10:00:00Z",
            expiry_timestamp="2026-12-30T10:05:00Z",
        )


def test_init_database_creates_tables(tmp_path: Path) -> None:
    """Verify SQLite bootstrap creates approvals, deployments, and audit_logs."""
    db_path = tmp_path / "pair_test.db"
    init_database(db_path)

    with get_connection(db_path) as conn:
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert {"approvals", "deployments", "audit_logs"}.issubset(tables)
