from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pair.audit.logger import AuditLogger
from pair.config.database import get_connection, init_database
from pair.config.schemas import ApprovalRecord


class ApprovalError(PermissionError):
    """Raised when deterministic approval validation or consumption fails."""


class ApprovalGate:
    """Deterministic SQLite approval gate for simulated operator sign-off.

    Note: The simulated operator identity allow-list is for academic demonstration
    only and is not production authentication.
    """

    def __init__(
        self,
        db_path: Path,
        authorized_operators: Iterable[str],
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self.db_path = db_path
        self.authorized_operators = frozenset(
            op.strip() for op in authorized_operators if op and op.strip()
        )
        self.audit_logger = audit_logger or AuditLogger(db_path)
        init_database(db_path)

    def _is_authorized_operator(self, approver_identity: str | None) -> bool:
        if not approver_identity or not approver_identity.strip():
            return False
        return approver_identity.strip() in self.authorized_operators

    def record_decision(
        self,
        incident_id: str,
        service: str,
        target_version: str,
        approver_identity: str,
        decision: Literal["APPROVED", "REJECTED"],
        ttl_seconds: int = 300,
        approved_action: Literal["rollback"] = "rollback",
    ) -> ApprovalRecord:
        """Record a simulated operator approval or rejection in SQLite."""
        if not self._is_authorized_operator(approver_identity):
            self.audit_logger.log_event(
                actor=approver_identity or "unknown",
                action="approval_decision",
                status="REJECTED_UNAUTHORIZED_IDENTITY",
                incident_id=incident_id,
                details={"service": service, "target_version": target_version},
            )
            raise ApprovalError(
                "Approver identity is not in the configured authorized demo operator allow-list."
            )

        now = datetime.now(UTC)
        expiry = now + timedelta(seconds=ttl_seconds)
        record = ApprovalRecord(
            approval_id=str(uuid.uuid4()),
            incident_id=incident_id,
            service=service,
            target_version=target_version,
            approved_action=approved_action,
            approver_identity=approver_identity.strip(),
            decision=decision,
            approval_timestamp=now.isoformat(),
            expiry_timestamp=expiry.isoformat(),
            consumed=0,
        )

        with get_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO approvals (
                    approval_id, incident_id, service, target_version, approved_action,
                    approver_identity, decision, approval_timestamp, expiry_timestamp, consumed
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.approval_id,
                    record.incident_id,
                    record.service,
                    record.target_version,
                    record.approved_action,
                    record.approver_identity,
                    record.decision,
                    record.approval_timestamp,
                    record.expiry_timestamp,
                    record.consumed,
                ),
            )

        self.audit_logger.log_event(
            actor=record.approver_identity,
            action="approval_decision",
            status=record.decision,
            incident_id=incident_id,
            details={
                "approval_id": record.approval_id,
                "service": service,
                "target_version": target_version,
                "note": "Academic demonstration only; not production authentication.",
            },
        )
        return record

    def get_approval(self, approval_id: str) -> ApprovalRecord | None:
        """Fetch an approval record by ID."""
        with get_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
        if row is None:
            return None
        return ApprovalRecord(
            approval_id=row["approval_id"],
            incident_id=row["incident_id"],
            service=row["service"],
            target_version=row["target_version"],
            approved_action=row["approved_action"],
            approver_identity=row["approver_identity"],
            decision=row["decision"],
            approval_timestamp=row["approval_timestamp"],
            expiry_timestamp=row["expiry_timestamp"],
            consumed=row["consumed"],
        )

    def consume_and_rollback_deployment(
        self,
        approval_id: str,
        incident_id: str,
        service: str,
        target_version: str,
        approved_action: str = "rollback",
        before_commit_hook: Callable[[], None] | None = None,
    ) -> dict[str, str]:
        """Atomically validate/consume approval and update simulated deployment state."""
        now_iso = datetime.now(UTC).isoformat()
        conn = get_connection(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")

            existing = conn.execute(
                "SELECT approver_identity FROM approvals WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
            if existing is None or not self._is_authorized_operator(existing["approver_identity"]):
                conn.execute("ROLLBACK;")
                self.audit_logger.log_event(
                    actor="deployment-gate",
                    action="consume_approval",
                    status="APPROVAL_REQUIRED_OR_INVALID",
                    incident_id=incident_id,
                    details={
                        "approval_id": approval_id,
                        "reason": "missing_or_unauthorized_identity",
                    },
                )
                raise ApprovalError("APPROVAL_REQUIRED_OR_INVALID")

            cursor = conn.execute(
                """
                UPDATE approvals
                SET consumed = 1
                WHERE approval_id = ?
                  AND incident_id = ?
                  AND service = ?
                  AND target_version = ?
                  AND approved_action = ?
                  AND decision = 'APPROVED'
                  AND approver_identity IS NOT NULL
                  AND TRIM(approver_identity) != ''
                  AND consumed = 0
                  AND expiry_timestamp > ?
                """,
                (
                    approval_id,
                    incident_id,
                    service,
                    target_version,
                    approved_action,
                    now_iso,
                ),
            )
            if cursor.rowcount != 1:
                conn.execute("ROLLBACK;")
                self.audit_logger.log_event(
                    actor="deployment-gate",
                    action="consume_approval",
                    status="APPROVAL_REQUIRED_OR_INVALID",
                    incident_id=incident_id,
                    details={"approval_id": approval_id, "service": service},
                )
                raise ApprovalError("APPROVAL_REQUIRED_OR_INVALID")

            dep_row = conn.execute(
                "SELECT current_version FROM deployments WHERE service = ?",
                (service,),
            ).fetchone()
            if dep_row is None:
                conn.execute("ROLLBACK;")
                raise ApprovalError(
                    f"Simulated deployment record not found for service '{service}'."
                )

            previous_version = str(dep_row["current_version"])
            if before_commit_hook is not None:
                before_commit_hook()

            dep_cursor = conn.execute(
                """
                UPDATE deployments
                SET previous_version = ?, current_version = ?,
                    updated_at = ?, status = 'rolled_back'
                WHERE service = ?
                """,
                (previous_version, target_version, now_iso, service),
            )
            if dep_cursor.rowcount != 1:
                conn.execute("ROLLBACK;")
                raise ApprovalError("Simulated deployment update failed.")

            conn.execute("COMMIT;")
        except ApprovalError:
            raise
        except Exception as exc:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
            self.audit_logger.log_event(
                actor="deployment-gate",
                action="consume_approval",
                status="ROLLED_BACK_ON_ERROR",
                incident_id=incident_id,
                details={"approval_id": approval_id, "error": str(exc)},
            )
            raise ApprovalError(f"Atomic rollback transaction failed: {exc}") from exc
        finally:
            conn.close()

        self.audit_logger.log_event(
            actor="deployment-gate",
            action="rollback",
            status="COMMITTED",
            incident_id=incident_id,
            details={
                "approval_id": approval_id,
                "service": service,
                "previous_version": previous_version,
                "current_version": target_version,
            },
        )
        return {
            "previous_version": previous_version,
            "current_version": target_version,
            "timestamp": now_iso,
        }
