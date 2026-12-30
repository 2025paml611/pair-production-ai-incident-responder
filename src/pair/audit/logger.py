from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pair.config.database import get_connection, init_database
from pair.config.schemas import AuditLogEntry

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_GOOGLE_API_KEY]"),
    (re.compile(r"sk-[0-9A-Za-z\-_]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED_TOKEN]"),
    (
        re.compile(r"(?i)(password|passwd|pwd|secret|token|api_key)\s*[:=]\s*[^\s,;\"']+"),
        r"\1=[REDACTED]",
    ),
    (re.compile(r"(?i)(postgres(?:ql)?|mysql|mongodb)://[^:\s]+:[^@\s]+@"), r"\1://[REDACTED]@"),
]


def redact_secrets(text: str) -> str:
    """Mask API keys, bearer tokens, passwords, and connection-string credentials."""
    masked = text
    for pattern, replacement in _SECRET_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {str(k): _redact_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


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
        masked_details = _redact_value(details or {})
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
