from pathlib import Path

from pair.a2a.db_specialist import DatabaseSpecialistAgent
from pair.config.database import init_database


def test_db_specialist_has_only_read_only_logs_metrics_mcp_client(tmp_path: Path) -> None:
    """Verify DatabaseSpecialistAgent has zero access to Deployment MCP or rollback."""
    db_path = tmp_path / "pair.db"
    init_database(db_path)
    agent = DatabaseSpecialistAgent(db_path=db_path, data_dir=tmp_path)

    mcp_client = agent._get_mcp_client()
    assert mcp_client.server_module == "pair.mcp_servers.logs_metrics_server"
    assert "rollback" not in mcp_client.allowed_tools
    assert "list_deploys" not in mcp_client.allowed_tools
    assert mcp_client.allowed_tools == frozenset(
        {"fetch_logs", "query_metrics", "get_service_health"}
    )
