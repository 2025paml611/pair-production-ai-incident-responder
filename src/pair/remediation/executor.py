from __future__ import annotations

from pathlib import Path
from typing import Any

from pair.mcp_servers.client import MCPClientWrapper


async def execute_rollback_and_verify(
    deployment_client: MCPClientWrapper,
    logs_metrics_client: MCPClientWrapper,
    incident_id: str,
    service: str,
    target_version: str,
    approval_id: str,
    db_path: Path | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute approval-gated rollback and re-verify service health via MCP."""
    rollback_args: dict[str, Any] = {
        "incident_id": incident_id,
        "service": service,
        "target_version": target_version,
        "approval_id": approval_id,
    }
    if db_path is not None:
        rollback_args["db_path"] = str(db_path)

    rollback_result = await deployment_client.call_tool(
        "rollback",
        rollback_args,
        incident_id=incident_id,
    )
    if "error" in rollback_result:
        return {"rollback": rollback_result, "post_remediation_health": None}

    health_args: dict[str, Any] = {"service": service}
    if data_dir is not None:
        health_args["data_dir"] = str(data_dir)

    health_result = await logs_metrics_client.call_tool(
        "get_service_health",
        health_args,
        incident_id=incident_id,
    )
    return {
        "rollback": rollback_result,
        "post_remediation_health": health_result,
    }
