from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from pair.approval.gate import ApprovalError, ApprovalGate
from pair.config.database import get_connection, init_database
from pair.config.settings import load_settings

mcp = MCPServer("pair-deployment")


def _error(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


@mcp.tool()
def list_deploys(
    service: str,
    limit: int = 10,
    db_path: str | None = None,
) -> dict[str, Any]:
    """List recent simulated deployments for a service (read-only)."""
    settings = load_settings()
    if settings.allowed_services and service not in settings.allowed_services:
        return _error("SERVICE_NOT_FOUND", f"Unknown service: {service}")
    if limit < 1 or limit > 100:
        return _error("INVALID_INPUT", "limit must be between 1 and 100")

    target_db = Path(db_path) if db_path else settings.db_path
    init_database(target_db)
    with get_connection(target_db) as conn:
        rows = conn.execute(
            """
            SELECT service, current_version, previous_version, commit_sha, updated_at, status
            FROM deployments
            WHERE service = ?
            LIMIT ?
            """,
            (service, limit),
        ).fetchall()

    deployments = [
        {
            "service": row["service"],
            "version": row["current_version"],
            "previous_version": row["previous_version"],
            "commit": row["commit_sha"],
            "timestamp": row["updated_at"],
            "status": row["status"],
        }
        for row in rows
    ]
    return {"deployments": deployments}


@mcp.tool()
def rollback(
    incident_id: str,
    service: str,
    target_version: str,
    approval_id: str,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Execute an approval-gated simulated rollback in one atomic SQLite transaction."""
    settings = load_settings()
    if settings.allowed_services and service not in settings.allowed_services:
        return _error("SERVICE_NOT_FOUND", f"Unknown service: {service}")

    target_db = Path(db_path) if db_path else settings.db_path
    gate = ApprovalGate(target_db, authorized_operators=settings.authorized_demo_operators)
    try:
        result = gate.consume_and_rollback_deployment(
            approval_id=approval_id,
            incident_id=incident_id,
            service=service,
            target_version=target_version,
            approved_action="rollback",
        )
    except ApprovalError as exc:
        return _error("APPROVAL_REQUIRED_OR_INVALID", str(exc))

    return {
        "success": True,
        "previous_version": result["previous_version"],
        "current_version": result["current_version"],
        "timestamp": result["timestamp"],
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
