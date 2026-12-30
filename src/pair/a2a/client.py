from __future__ import annotations

import uuid
from typing import Any

import httpx

from pair.audit.logger import AuditLogger


class A2ADBSpecialistClient:
    """A2A Protocol v1.0 JSON-RPC client for the Database Specialist Agent."""

    def __init__(
        self,
        base_url: str = "http://localhost:8001",
        audit_logger: AuditLogger | None = None,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.audit_logger = audit_logger
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def fetch_agent_card(self) -> dict[str, Any]:
        """Fetch the A2A v1.0 Agent Card from /.well-known/agent-card.json."""
        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout_seconds,
            transport=self.transport,
        ) as client:
            resp = await client.get("/.well-known/agent-card.json")
            resp.raise_for_status()
            data = resp.json()
            return dict(data)

    async def investigate_db_incident(
        self,
        incident_id: str,
        service: str,
        time_window: dict[str, str],
        observed_symptoms: list[str],
        initial_evidence_ids: list[str],
    ) -> dict[str, Any] | None:
        """Send a SendMessage A2A v1.0 request; issues CancelTask on timeout."""
        req_id = f"req-{incident_id}-{uuid.uuid4().hex[:6]}"
        context_id = f"ctx-{incident_id}"
        payload = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": f"msg-{uuid.uuid4()}",
                    "contextId": context_id,
                    "role": "ROLE_USER",
                    "parts": [
                        {
                            "mediaType": "application/json",
                            "data": {
                                "incident_id": incident_id,
                                "service": service,
                                "time_window": time_window,
                                "observed_symptoms": observed_symptoms,
                                "initial_evidence_ids": initial_evidence_ids,
                            },
                        }
                    ],
                }
            },
        }
        headers = {"A2A-Version": "1.0", "Content-Type": "application/json"}

        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout_seconds,
                transport=self.transport,
            ) as client:
                resp = await client.post("/", json=payload, headers=headers)
                resp.raise_for_status()
                body = resp.json()
        except httpx.TimeoutException:
            if self.audit_logger:
                self.audit_logger.log_event(
                    actor="a2a-client",
                    action="SendMessage",
                    status="A2A_TIMEOUT",
                    incident_id=incident_id,
                    details={"timeout_seconds": self.timeout_seconds},
                )
            await self._send_cancel(task_id=f"task-{incident_id}")
            return None
        except Exception as exc:
            if self.audit_logger:
                self.audit_logger.log_event(
                    actor="a2a-client",
                    action="SendMessage",
                    status="A2A_ERROR",
                    incident_id=incident_id,
                    details={"error": str(exc)},
                )
            return None

        if "error" in body:
            return None
        task = body.get("result", {}).get("task", {})
        if task.get("status", {}).get("state") != "TASK_STATE_COMPLETED":
            return None
        artifacts = task.get("artifacts", [])
        if not artifacts:
            return None
        parts = artifacts[0].get("parts", [])
        if not parts:
            return None
        data = parts[0].get("data")
        return dict(data) if isinstance(data, dict) else None

    async def _send_cancel(self, task_id: str) -> None:
        cancel_payload = {
            "jsonrpc": "2.0",
            "id": f"cancel-{uuid.uuid4().hex[:6]}",
            "method": "CancelTask",
            "params": {"id": task_id},
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url,
                timeout=5.0,
                transport=self.transport,
            ) as client:
                await client.post(
                    "/",
                    json=cancel_payload,
                    headers={"A2A-Version": "1.0", "Content-Type": "application/json"},
                )
        except Exception:
            pass
