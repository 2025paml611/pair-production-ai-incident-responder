from pathlib import Path

from pair.audit.logger import AuditLogger


def test_audit_logger_masks_secrets_before_persisting(tmp_path: Path) -> None:
    """Verify API keys, bearer tokens, passwords, and DB URIs are redacted."""
    db_path = tmp_path / "audit_test.db"
    logger = AuditLogger(db_path)

    logger.log_event(
        actor="pair-orchestrator",
        action="fetch_logs",
        status="SUCCESS",
        incident_id="INC-001",
        details={
            "api_key": "AIzaSyDummyKey12345678901234567890",
            "header": "Bearer supersecrettoken123",
            "dsn": "postgresql://admin:s3cr3tp4ss@db.internal:5432/prod",
        },
    )

    events = logger.get_events(incident_id="INC-001")
    assert len(events) == 1
    serialized = str(events[0].details)
    assert "AIzaSyDummyKey" not in serialized
    assert "supersecrettoken123" not in serialized
    assert "s3cr3tp4ss" not in serialized
    assert "[REDACTED_GOOGLE_API_KEY]" in serialized
    assert "[REDACTED_TOKEN]" in serialized
    assert "[REDACTED]" in serialized
