import asyncio
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from pair.a2a.client import A2ADBSpecialistClient
from pair.a2a.server import create_a2a_app
from pair.config.database import init_database


def test_a2a_agent_card_and_send_message_v1_0(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    (data_dir / "logs").mkdir(parents=True)
    (data_dir / "metrics").mkdir(parents=True)
    (data_dir / "logs" / "orders.json").write_text(
        json.dumps(
            [
                {
                    "log_id": "log-101",
                    "timestamp": "2026-12-29T10:12:00Z",
                    "service": "orders-service",
                    "level": "ERROR",
                    "message": "psycopg2 connection pool exhausted (100/100)",
                }
            ]
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "pair.db"
    init_database(db_path)

    app = create_a2a_app(db_path=db_path, data_dir=data_dir)
    transport = httpx.ASGITransport(app=app)
    client = A2ADBSpecialistClient(base_url="http://testserver", transport=transport)

    async def _run() -> None:
        card = await client.fetch_agent_card()
        assert card["supportedInterfaces"][0]["protocolVersion"] == "1.0"
        assert "url" not in card

        res = await client.investigate_db_incident(
            incident_id="INC-002",
            service="orders-service",
            time_window={"start": "2026-12-29T10:00:00Z", "end": "2026-12-29T10:30:00Z"},
            observed_symptoms=["HTTP 504 timeouts", "psycopg2 pool exhausted"],
            initial_evidence_ids=["log-101"],
        )
        assert res is not None
        assert "pool" in res["likely_root_cause"].lower()
        assert "log-101" in res["supporting_evidence"]

    asyncio.run(_run())


def test_a2a_rejects_missing_version_header_and_invalid_top_level_params(tmp_path: Path) -> None:
    db_path = tmp_path / "pair.db"
    init_database(db_path)
    app = create_a2a_app(db_path=db_path, data_dir=tmp_path)
    tc = TestClient(app)

    no_hdr = tc.post("/", json={"jsonrpc": "2.0", "id": "1", "method": "ListTasks", "params": {}})
    assert no_hdr.json()["error"]["code"] == -32600

    bad_params = tc.post(
        "/",
        headers={"A2A-Version": "1.0"},
        json={
            "jsonrpc": "2.0",
            "id": "2",
            "method": "SendMessage",
            "params": {"contextId": "ctx-bad", "message": {}},
        },
    )
    assert bad_params.json()["error"]["code"] == -32602
