from pathlib import Path

from pair.approval.gate import ApprovalGate
from pair.config.database import get_connection, init_database


def _seed_deployment(
    db_path: Path, service: str = "orders-service", version: str = "1.1.0"
) -> None:
    init_database(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO deployments (
                service, current_version, previous_version, commit_sha, updated_at, status
            )
            VALUES (?, ?, '1.0.0', 'abc123', '2026-12-30T09:00:00Z', 'active')
            """,
            (service, version),
        )


def test_approval_gate_happy_path_consumes_and_rolls_back(tmp_path: Path) -> None:
    db_path = tmp_path / "gate.db"
    _seed_deployment(db_path)
    gate = ApprovalGate(db_path, authorized_operators=["demo-oncall-1"])

    record = gate.record_decision(
        incident_id="INC-001",
        service="orders-service",
        target_version="1.0.0",
        approver_identity="demo-oncall-1",
        decision="APPROVED",
    )
    assert record.consumed == 0

    result = gate.consume_and_rollback_deployment(
        approval_id=record.approval_id,
        incident_id="INC-001",
        service="orders-service",
        target_version="1.0.0",
    )
    assert result["previous_version"] == "1.1.0"
    assert result["current_version"] == "1.0.0"

    updated = gate.get_approval(record.approval_id)
    assert updated is not None
    assert updated.consumed == 1
