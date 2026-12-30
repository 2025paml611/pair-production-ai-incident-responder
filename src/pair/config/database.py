from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL,
    service TEXT NOT NULL,
    target_version TEXT NOT NULL,
    approved_action TEXT NOT NULL,
    approver_identity TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('APPROVED', 'REJECTED')),
    approval_timestamp TEXT NOT NULL,
    expiry_timestamp TEXT NOT NULL,
    consumed INTEGER NOT NULL DEFAULT 0 CHECK (consumed IN (0, 1))
);

CREATE TABLE IF NOT EXISTS deployments (
    service TEXT PRIMARY KEY,
    current_version TEXT NOT NULL,
    previous_version TEXT,
    commit_sha TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'rolled_back', 'failed'))
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    timestamp TEXT NOT NULL,
    incident_id TEXT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    details_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_incident ON audit_logs (incident_id);
CREATE INDEX IF NOT EXISTS idx_approvals_incident ON approvals (incident_id);
"""


def get_connection(db_path: Path, timeout_seconds: float = 5.0) -> sqlite3.Connection:
    """Open a SQLite connection configured for atomic transactions."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(db_path),
        timeout=timeout_seconds,
        isolation_level=None,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_database(db_path: Path) -> None:
    """Initialize the shared SQLite schema (approvals, deployments, audit_logs)."""
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
