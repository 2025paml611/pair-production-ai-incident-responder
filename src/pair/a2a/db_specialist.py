from __future__ import annotations

from pathlib import Path
from typing import Any

from pair.guardrails.masking import redact_secrets
from pair.mcp_servers.client import MCPClientWrapper, create_logs_metrics_client


class DatabaseSpecialistAgent:
    """Independent A2A Database Specialist with its own read-only Logs & Metrics MCP client.

    Least-privilege guarantee: has zero connection, configuration, or access to
    Deployment MCP Server or rollback.
    """

    def __init__(
        self,
        db_path: Path,
        data_dir: Path | None = None,
        mcp_timeout_seconds: float = 10.0,
    ) -> None:
        self.db_path = db_path
        self.data_dir = data_dir
        self.mcp_timeout_seconds = mcp_timeout_seconds
        self._logs_client: MCPClientWrapper | None = None

    def _get_mcp_client(self) -> MCPClientWrapper:
        if self._logs_client is None:
            self._logs_client = create_logs_metrics_client(
                db_path=self.db_path,
                timeout_seconds=self.mcp_timeout_seconds,
                max_retries=2,
            )
        return self._logs_client

    async def close(self) -> None:
        """Clean up standalone MCP client reference."""
        self._logs_client = None

    async def investigate(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Investigate database symptoms using read-only telemetry via own MCP client."""
        incident_id = str(payload.get("incident_id", "unknown"))
        service = str(payload.get("service", ""))
        time_window = payload.get("time_window", {})
        start_time = str(time_window.get("start", "2026-12-01T00:00:00Z"))
        end_time = str(time_window.get("end", "2026-12-31T23:59:59Z"))
        symptoms = [str(s) for s in payload.get("observed_symptoms", [])]
        evidence_ids = [str(e) for e in payload.get("initial_evidence_ids", [])]

        client = self._get_mcp_client()
        findings: list[str] = []

        try:
            log_args: dict[str, Any] = {
                "service": service,
                "start_time": start_time,
                "end_time": end_time,
                "limit": 100,
            }
            if self.data_dir is not None:
                log_args["data_dir"] = str(self.data_dir)
            logs_res = await client.call_tool("fetch_logs", log_args, incident_id=incident_id)
            for entry in logs_res.get("logs", []):
                msg = redact_secrets(str(entry.get("message", "")))
                if any(
                    kw in msg.lower()
                    for kw in ("pool", "deadlock", "slow", "lock", "timeout", "db")
                ):
                    findings.append(f"Log {entry.get('log_id')}: {msg}")
                    if entry.get("log_id"):
                        evidence_ids.append(str(entry["log_id"]))

            metric_args: dict[str, Any] = {
                "service": service,
                "metric_name": "db_connections_active",
                "start_time": start_time,
                "end_time": end_time,
            }
            if self.data_dir is not None:
                metric_args["data_dir"] = str(self.data_dir)
            metrics_res = await client.call_tool(
                "query_metrics", metric_args, incident_id=incident_id
            )
            for pt in metrics_res.get("series", []):
                findings.append(
                    f"Metric {pt.get('metric_id')}: db_connections_active={pt.get('value')}"
                )
                if pt.get("metric_id"):
                    evidence_ids.append(str(pt["metric_id"]))
        except Exception as exc:
            findings.append(f"Telemetry lookup degraded: {redact_secrets(str(exc))}")

        combined_text = " ".join(symptoms + findings).lower()
        if "deadlock" in combined_text:
            likely_root_cause = "Database deadlock under concurrent write transactions."
            confidence = 0.88
        elif "pool" in combined_text or "slow" in combined_text:
            likely_root_cause = (
                "Database connection pool exhaustion caused by slow or unindexed queries."
            )
            confidence = 0.91
        else:
            likely_root_cause = "Database resource contention or elevated query latency."
            confidence = 0.72

        deduped_evidence = list(dict.fromkeys(evidence_ids))
        return {
            "findings": findings or ["Analyzed database symptoms from incident payload."],
            "likely_root_cause": likely_root_cause,
            "confidence": confidence,
            "supporting_evidence": deduped_evidence,
        }
