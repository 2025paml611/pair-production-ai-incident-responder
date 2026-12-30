from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pair.config.database import get_connection, init_database
from pair.config.schemas import AuditLogEntry
from pair.guardrails.masking import redact_value


class AuditLogger:
    """Append-only SQLite audit logger with mandatory secret masking."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        init_database(db_path)

    def log_event(
        self,
        actor: str,
        action: str,
        status: str,
        incident_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditLogEntry:
        """Mask secrets in details and append an immutable audit record to SQLite."""
        masked_details = redact_value(details or {})
        entry = AuditLogEntry(
            event_id=str(uuid.uuid4()),
            timestamp=datetime.now(UTC).isoformat(),
            incident_id=incident_id,
            actor=actor,
            action=action,
            status=status,
            details=masked_details,
        )
        with get_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (
                    event_id, timestamp, incident_id, actor, action, status, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.event_id,
                    entry.timestamp,
                    entry.incident_id,
                    entry.actor,
                    entry.action,
                    entry.status,
                    json.dumps(entry.details, sort_keys=True),
                ),
            )
        return entry

    def get_events(self, incident_id: str | None = None) -> list[AuditLogEntry]:
        """Retrieve audit log entries, optionally filtered by incident_id."""
        query = (
            "SELECT event_id, timestamp, incident_id, actor, action, status, details_json "
            "FROM audit_logs"
        )
        params: tuple[Any, ...] = ()
        if incident_id is not None:
            query += " WHERE incident_id = ?"
            params = (incident_id,)
        query += " ORDER BY id ASC"

        with get_connection(self.db_path) as conn:
            rows = conn.execute(query, params).fetchall()

        return [
            AuditLogEntry(
                event_id=row["event_id"],
                timestamp=row["timestamp"],
                incident_id=row["incident_id"],
                actor=row["actor"],
                action=row["action"],
                status=row["status"],
                details=json.loads(row["details_json"]),
            )
            for row in rows
        ]
