from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from pair.audit.logger import AuditLogger
from pair.guardrails.validators import ALLOWED_MCP_TOOLS, validate_tool_call


class MCPClientWrapper:
    """Typed stdio MCP client with allow-list enforcement, timeouts, and retries."""

    def __init__(
        self,
        server_module: str,
        audit_logger: AuditLogger,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        allowed_tools: Iterable[str] = ALLOWED_MCP_TOOLS,
        python_executable: str | None = None,
    ) -> None:
        self.server_module = server_module
        self.audit_logger = audit_logger
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.allowed_tools = frozenset(allowed_tools)
        self.python_executable = python_executable or sys.executable

    def _server_params(self) -> StdioServerParameters:
        src_dir = str(Path(__file__).resolve().parents[3] / "src")
        env = {**os.environ, "PYTHONPATH": src_dir}
        return StdioServerParameters(
            command=self.python_executable,
            args=["-m", self.server_module],
            env=env,
        )

    async def list_tools(self) -> list[str]:
        """List tool names exposed by the target MCP server."""
        params = self._server_params()
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), timeout=self.timeout_seconds)
                result = await asyncio.wait_for(session.list_tools(), timeout=self.timeout_seconds)
                return [tool.name for tool in result.tools]

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        incident_id: str | None = None,
    ) -> dict[str, Any]:
        """Invoke an allow-listed MCP tool over stdio with timeout and bounded retries."""
        validate_tool_call(tool_name, self.allowed_tools)

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                result = await self._invoke_once(tool_name, arguments)
                self.audit_logger.log_event(
                    actor="mcp-client",
                    action=f"mcp:{tool_name}",
                    status="ERROR" if "error" in result else "SUCCESS",
                    incident_id=incident_id,
                    details={
                        "server": self.server_module,
                        "arguments": arguments,
                        "result": result,
                    },
                )
                return result
            except (TimeoutError, OSError, RuntimeError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.1 * (attempt + 1))

        self.audit_logger.log_event(
            actor="mcp-client",
            action=f"mcp:{tool_name}",
            status="FAILED_AFTER_RETRIES",
            incident_id=incident_id,
            details={"server": self.server_module, "error": str(last_exc)},
        )
        raise RuntimeError(
            f"MCP tool '{tool_name}' failed after {self.max_retries + 1} attempts: {last_exc}"
        ) from last_exc

    async def _invoke_once(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        params = self._server_params()
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), timeout=self.timeout_seconds)
                res = await asyncio.wait_for(
                    session.call_tool(tool_name, arguments),
                    timeout=self.timeout_seconds,
                )
                if res.content and hasattr(res.content[0], "text"):
                    parsed = json.loads(res.content[0].text)
                    if isinstance(parsed, dict):
                        return parsed
                return {"raw": str(res.content)}


def create_logs_metrics_client(
    db_path: Path,
    timeout_seconds: float = 10.0,
    max_retries: int = 2,
) -> MCPClientWrapper:
    """Create a read-only MCP client scoped to Logs & Metrics tools."""
    return MCPClientWrapper(
        server_module="pair.mcp_servers.logs_metrics_server",
        audit_logger=AuditLogger(db_path),
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        allowed_tools=("fetch_logs", "query_metrics", "get_service_health"),
    )


def create_deployment_client(
    db_path: Path,
    timeout_seconds: float = 10.0,
    max_retries: int = 2,
) -> MCPClientWrapper:
    """Create an MCP client scoped to Deployment tools (list_deploys + gated rollback)."""
    return MCPClientWrapper(
        server_module="pair.mcp_servers.deployment_server",
        audit_logger=AuditLogger(db_path),
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        allowed_tools=("list_deploys", "rollback"),
    )
