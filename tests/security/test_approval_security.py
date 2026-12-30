from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pair.approval.gate import ApprovalError, ApprovalGate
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


def test_rejects_unauthorized_non_empty_and_empty_identities(tmp_path: Path) -> None:
    db_path = tmp_path / "sec_id.db"
    _seed_deployment(db_path)
    gate = ApprovalGate(db_path, authorized_operators=["demo-oncall-1"])

    with pytest.raises(ApprovalError, match="allow-list"):
        gate.record_decision("INC-001", "orders-service", "1.0.0", "", "APPROVED")

    with pytest.raises(ApprovalError, match="allow-list"):
        gate.record_decision("INC-001", "orders-service", "1.0.0", "random-user", "APPROVED")


def test_rejects_missing_invalid_mismatched_expired_and_reused_approvals(tmp_path: Path) -> None:
    db_path = tmp_path / "sec_neg.db"
    _seed_deployment(db_path)
    gate = ApprovalGate(db_path, authorized_operators=["demo-oncall-1"])

    with pytest.raises(ApprovalError, match="APPROVAL_REQUIRED_OR_INVALID"):
        gate.consume_and_rollback_deployment(
            "non-existent-id", "INC-001", "orders-service", "1.0.0"
        )

    rec = gate.record_decision("INC-001", "orders-service", "1.0.0", "demo-oncall-1", "APPROVED")

    # Mismatched incident, service, target_version, approved_action
    for args in [
        (rec.approval_id, "INC-999", "orders-service", "1.0.0", "rollback"),
        (rec.approval_id, "INC-001", "checkout-service", "1.0.0", "rollback"),
        (rec.approval_id, "INC-001", "orders-service", "0.9.0", "rollback"),
        (rec.approval_id, "INC-001", "orders-service", "1.0.0", "delete"),
    ]:
        with pytest.raises(ApprovalError, match="APPROVAL_REQUIRED_OR_INVALID"):
            gate.consume_and_rollback_deployment(*args)

    # Valid consumption succeeds once, then reuse fails
    gate.consume_and_rollback_deployment(rec.approval_id, "INC-001", "orders-service", "1.0.0")
    with pytest.raises(ApprovalError, match="APPROVAL_REQUIRED_OR_INVALID"):
        gate.consume_and_rollback_deployment(rec.approval_id, "INC-001", "orders-service", "1.0.0")

    # Expired approval fails
    expired = gate.record_decision(
        "INC-002", "orders-service", "1.0.0", "demo-oncall-1", "APPROVED", ttl_seconds=-10
    )
    assert datetime.fromisoformat(expired.expiry_timestamp) < datetime.now(UTC) + timedelta(
        seconds=1
    )
    with pytest.raises(ApprovalError, match="APPROVAL_REQUIRED_OR_INVALID"):
        gate.consume_and_rollback_deployment(
            expired.approval_id, "INC-002", "orders-service", "1.0.0"
        )


def test_concurrent_duplicate_rollbacks_allow_only_one_success(tmp_path: Path) -> None:
    db_path = tmp_path / "sec_conc.db"
    _seed_deployment(db_path)
    gate = ApprovalGate(db_path, authorized_operators=["demo-oncall-1"])
    rec = gate.record_decision("INC-001", "orders-service", "1.0.0", "demo-oncall-1", "APPROVED")

    def _attempt() -> str:
        try:
            gate.consume_and_rollback_deployment(
                rec.approval_id, "INC-001", "orders-service", "1.0.0"
            )
            return "SUCCESS"
        except ApprovalError:
            return "REJECTED"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _attempt(), range(4)))

    assert results.count("SUCCESS") == 1
    assert results.count("REJECTED") == 3


def test_simulated_deployment_failure_rolls_back_approval_consumption(tmp_path: Path) -> None:
    db_path = tmp_path / "sec_atomic.db"
    _seed_deployment(db_path)
    gate = ApprovalGate(db_path, authorized_operators=["demo-oncall-1"])
    rec = gate.record_decision("INC-001", "orders-service", "1.0.0", "demo-oncall-1", "APPROVED")

    def _boom() -> None:
        raise RuntimeError("Simulated DB write failure")

    with pytest.raises(ApprovalError, match="Atomic rollback transaction failed"):
        gate.consume_and_rollback_deployment(
            rec.approval_id,
            "INC-001",
            "orders-service",
            "1.0.0",
            before_commit_hook=_boom,
        )

    persisted = gate.get_approval(rec.approval_id)
    assert persisted is not None
    assert persisted.consumed == 0
