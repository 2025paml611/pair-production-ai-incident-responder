from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from pair.a2a.agent_card import build_agent_card
from pair.a2a.db_specialist import DatabaseSpecialistAgent
from pair.config.settings import load_settings


def _rpc_error(req_id: Any, code: int, message: str) -> JSONResponse:
    return JSONResponse(
        content={"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}},
        status_code=200,
    )


def create_a2a_app(
    db_path: Path | None = None,
    data_dir: Path | None = None,
    base_url: str = "http://localhost:8001",
) -> FastAPI:
    """Create the standalone A2A Protocol v1.0 Database Specialist FastAPI app."""
    settings = load_settings()
    specialist = DatabaseSpecialistAgent(
        db_path=db_path or settings.db_path,
        data_dir=data_dir or settings.data_dir,
        mcp_timeout_seconds=float(settings.mcp_tool_timeout_seconds),
    )
    tasks: dict[str, dict[str, Any]] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
        yield
        await specialist.close()

    app = FastAPI(title="PAIR Database Specialist A2A Server", lifespan=lifespan)

    @app.get("/.well-known/agent-card.json")
    async def get_agent_card() -> dict[str, Any]:
        return build_agent_card(base_url=base_url)

    @app.post("/")
    async def handle_jsonrpc(
        request: Request,
        a2a_version: str | None = Header(default=None, alias="A2A-Version"),
    ) -> JSONResponse:
        body = await request.json()
        req_id = body.get("id")
        if a2a_version != "1.0":
            return _rpc_error(
                req_id, -32600, "Missing or unsupported A2A-Version header (expected 1.0)."
            )

        method = body.get("method")
        params = body.get("params", {})

        if method == "SendMessage":
            if "contextId" in params or "taskId" in params:
                return _rpc_error(
                    req_id,
                    -32602,
                    "Invalid params: contextId and taskId must reside inside params.message.",
                )
            message = params.get("message", {})
            parts = message.get("parts", [])
            if not parts or "data" not in parts[0]:
                return _rpc_error(req_id, -32602, "Invalid params: expected parts[0].data.")

            payload = parts[0]["data"]
            context_id = message.get("contextId") or f"ctx-{uuid.uuid4()}"
            task_id = f"task-{uuid.uuid4()}"
            result_data = await specialist.investigate(payload)
            task = {
                "id": task_id,
                "contextId": context_id,
                "status": {"state": "TASK_STATE_COMPLETED"},
                "artifacts": [
                    {
                        "artifactId": f"db-findings-{payload.get('incident_id', 'unknown')}",
                        "parts": [{"mediaType": "application/json", "data": result_data}],
                    }
                ],
            }
            tasks[task_id] = task
            return JSONResponse(content={"jsonrpc": "2.0", "id": req_id, "result": {"task": task}})

        if method == "GetTask":
            task_id = params.get("id")
            if task_id not in tasks:
                return _rpc_error(req_id, -32602, f"Unknown task id: {task_id}")
            return JSONResponse(
                content={"jsonrpc": "2.0", "id": req_id, "result": {"task": tasks[task_id]}}
            )

        if method == "ListTasks":
            return JSONResponse(
                content={"jsonrpc": "2.0", "id": req_id, "result": {"tasks": list(tasks.values())}}
            )

        if method == "CancelTask":
            task_id = params.get("id")
            if task_id in tasks:
                tasks[task_id]["status"] = {"state": "TASK_STATE_CANCELED"}
                return JSONResponse(
                    content={"jsonrpc": "2.0", "id": req_id, "result": {"task": tasks[task_id]}}
                )
            return JSONResponse(
                content={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"task": {"id": task_id, "status": {"state": "TASK_STATE_CANCELED"}}},
                }
            )

        return _rpc_error(req_id, -32601, f"Method not found: {method}")

    return app


app = create_a2a_app()
