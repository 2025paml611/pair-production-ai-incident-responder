import asyncio
import json
from pathlib import Path

from pair.approval.gate import ApprovalGate
from pair.config.database import get_connection, init_database
from pair.mcp_servers.client import create_deployment_client, create_logs_metrics_client
from pair.remediation.executor import execute_rollback_and_verify


def _seed_telemetry_and_db(tmp_path: Path) -> tuple[Path, Path]:
    data_dir = tmp_path / "data"
    (data_dir / "logs").mkdir(parents=True)
    (data_dir / "metrics").mkdir(parents=True)

    (data_dir / "logs" / "orders.json").write_text(
        json.dumps(
            [
                {
                    "log_id": "log-001",
                    "timestamp": "2026-12-30T10:05:00Z",
                    "service": "orders-service",
                    "level": "ERROR",
                    "message": "HTTP 500 Internal Server Error",
                }
            ]
        ),
        encoding="utf-8",
    )
    (data_dir / "metrics" / "orders_latency.json").write_text(
        json.dumps(
            {
                "service": "orders-service",
                "metric_name": "p99_latency_ms",
                "unit": "ms",
                "series": [
                    {"metric_id": "m-1", "timestamp": "2026-12-30T10:05:00Z", "value": 1450.0}
                ],
            }
        ),
        encoding="utf-8",
    )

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
    return data_dir, db_path


def test_mcp_servers_stdio_roundtrip_and_remediation(tmp_path: Path) -> None:
    data_dir, db_path = _seed_telemetry_and_db(tmp_path)
    logs_client = create_logs_metrics_client(db_path)
    deploy_client = create_deployment_client(db_path)

    async def _run() -> None:
        logs_res = await logs_client.call_tool(
            "fetch_logs",
            {
                "service": "orders-service",
                "start_time": "2026-12-30T10:00:00Z",
                "end_time": "2026-12-30T10:30:00Z",
                "data_dir": str(data_dir),
            },
            incident_id="INC-001",
        )
        assert len(logs_res["logs"]) == 1
        assert logs_res["logs"][0]["log_id"] == "log-001"

        metrics_res = await logs_client.call_tool(
            "query_metrics",
            {
                "service": "orders-service",
                "metric_name": "p99_latency_ms",
                "start_time": "2026-12-30T10:00:00Z",
                "end_time": "2026-12-30T10:30:00Z",
                "data_dir": str(data_dir),
            },
            incident_id="INC-001",
        )
        assert metrics_res["unit"] == "ms"
        assert len(metrics_res["series"]) == 1

        deploys_res = await deploy_client.call_tool(
            "list_deploys",
            {"service": "orders-service", "db_path": str(db_path)},
            incident_id="INC-001",
        )
        assert deploys_res["deployments"][0]["version"] == "1.1.0"

        gate = ApprovalGate(db_path, authorized_operators=["demo-oncall-1"])
        approval = gate.record_decision(
            "INC-001", "orders-service", "1.0.0", "demo-oncall-1", "APPROVED"
        )
        remediation = await execute_rollback_and_verify(
            deployment_client=deploy_client,
            logs_metrics_client=logs_client,
            incident_id="INC-001",
            service="orders-service",
            target_version="1.0.0",
            approval_id=approval.approval_id,
            db_path=db_path,
            data_dir=data_dir,
        )
        assert remediation["rollback"]["success"] is True
        assert remediation["rollback"]["current_version"] == "1.0.0"
        assert remediation["post_remediation_health"]["status"] == "healthy"

    asyncio.run(_run())


def test_logs_metrics_validation_errors(tmp_path: Path) -> None:
    data_dir, db_path = _seed_telemetry_and_db(tmp_path)
    logs_client = create_logs_metrics_client(db_path)

    async def _run() -> None:
        bad_limit = await logs_client.call_tool(
            "fetch_logs",
            {
                "service": "orders-service",
                "start_time": "2026-12-30T10:00:00Z",
                "end_time": "2026-12-30T10:30:00Z",
                "limit": 999,
                "data_dir": str(data_dir),
            },
        )
        assert bad_limit["error"]["code"] == "INVALID_INPUT"

        bad_svc = await logs_client.call_tool(
            "get_service_health",
            {"service": "unknown-service", "data_dir": str(data_dir)},
        )
        assert bad_svc["error"]["code"] == "SERVICE_NOT_FOUND"

    asyncio.run(_run())
