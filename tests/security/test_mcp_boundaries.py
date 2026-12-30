import asyncio
from pathlib import Path

import pytest

from pair.config.database import get_connection, init_database
from pair.mcp_servers.client import create_deployment_client, create_logs_metrics_client


def test_logs_metrics_server_exposes_zero_write_tools(tmp_path: Path) -> None:
    db_path = tmp_path / "pair.db"
    init_database(db_path)
    logs_client = create_logs_metrics_client(db_path)

    tools = asyncio.run(logs_client.list_tools())
    assert set(tools) == {"fetch_logs", "query_metrics", "get_service_health"}
    assert "rollback" not in tools


def test_mcp_client_blocks_unlisted_tools_and_unauthorized_rollback(tmp_path: Path) -> None:
    db_path = tmp_path / "pair.db"
    init_database(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO deployments (
                service, current_version, previous_version, commit_sha, updated_at, status
            )
            VALUES ('orders-service', '1.1.0', '1.0.0', 'abc123', '2026-12-30T09:00:00Z', 'active')
            """
        )

    deploy_client = create_deployment_client(db_path)

    with pytest.raises(PermissionError, match="allowed tool list"):
        asyncio.run(deploy_client.call_tool("delete_database", {}))

    res = asyncio.run(
        deploy_client.call_tool(
            "rollback",
            {
                "incident_id": "INC-001",
                "service": "orders-service",
                "target_version": "1.0.0",
                "approval_id": "invalid-approval-id",
                "db_path": str(db_path),
            },
            incident_id="INC-001",
        )
    )
    assert res["error"]["code"] == "APPROVAL_REQUIRED_OR_INVALID"
