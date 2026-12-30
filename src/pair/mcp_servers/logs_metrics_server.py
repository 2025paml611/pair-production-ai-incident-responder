from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from pair.config.settings import load_settings

mcp = MCPServer("pair-logs-metrics")


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _error(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


@mcp.tool()
def fetch_logs(
    service: str,
    start_time: str,
    end_time: str,
    level: str | None = None,
    limit: int = 100,
    data_dir: str | None = None,
) -> dict[str, Any]:
    """Fetch filtered read-only log entries for a service within a time window."""
    settings = load_settings()
    if settings.allowed_services and service not in settings.allowed_services:
        return _error("SERVICE_NOT_FOUND", f"Unknown service: {service}")
    if limit < 1 or limit > settings.max_log_fetch_limit:
        return _error(
            "INVALID_INPUT", f"limit must be between 1 and {settings.max_log_fetch_limit}"
        )

    try:
        start_dt = _parse_iso(start_time)
        end_dt = _parse_iso(end_time)
    except ValueError as exc:
        return _error("INVALID_INPUT", f"Invalid ISO-8601 timestamp: {exc}")

    base_dir = Path(data_dir) if data_dir else settings.data_dir
    logs_dir = base_dir / "logs"
    if not logs_dir.is_dir():
        return _error("DATA_UNAVAILABLE", "Logs directory is not available.")

    entries: list[dict[str, Any]] = []
    for path in sorted(logs_dir.glob("*.json*")):
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            continue
        if path.suffix == ".jsonl":
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        else:
            loaded = json.loads(text)
            rows = loaded if isinstance(loaded, list) else [loaded]

        for row in rows:
            if row.get("service") != service:
                continue
            if level and row.get("level") != level:
                continue
            ts = row.get("timestamp", "")
            try:
                row_dt = _parse_iso(ts)
            except ValueError:
                continue
            if start_dt <= row_dt <= end_dt:
                entries.append(row)

    truncated = len(entries) > limit
    return {"logs": entries[:limit], "truncated": truncated}


@mcp.tool()
def query_metrics(
    service: str,
    metric_name: str,
    start_time: str,
    end_time: str,
    data_dir: str | None = None,
) -> dict[str, Any]:
    """Query read-only time-series metrics for a service."""
    settings = load_settings()
    if settings.allowed_services and service not in settings.allowed_services:
        return _error("SERVICE_NOT_FOUND", f"Unknown service: {service}")

    try:
        start_dt = _parse_iso(start_time)
        end_dt = _parse_iso(end_time)
    except ValueError as exc:
        return _error("INVALID_INPUT", f"Invalid ISO-8601 timestamp: {exc}")

    base_dir = Path(data_dir) if data_dir else settings.data_dir
    metrics_dir = base_dir / "metrics"
    if not metrics_dir.is_dir():
        return _error("DATA_UNAVAILABLE", "Metrics directory is not available.")

    series: list[dict[str, Any]] = []
    unit = "unknown"
    for path in sorted(metrics_dir.glob("*.json")):
        loaded = json.loads(path.read_text(encoding="utf-8"))
        items = loaded if isinstance(loaded, list) else [loaded]
        for item in items:
            if item.get("service") != service or item.get("metric_name") != metric_name:
                continue
            unit = str(item.get("unit", unit))
            for pt in item.get("series", []):
                try:
                    pt_dt = _parse_iso(pt.get("timestamp", ""))
                except ValueError:
                    continue
                if start_dt <= pt_dt <= end_dt:
                    series.append(pt)

    return {"series": series, "unit": unit}


@mcp.tool()
def get_service_health(
    service: str,
    data_dir: str | None = None,
) -> dict[str, Any]:
    """Return simulated read-only health status for a service."""
    settings = load_settings()
    if settings.allowed_services and service not in settings.allowed_services:
        return _error("SERVICE_NOT_FOUND", f"Unknown service: {service}")

    base_dir = Path(data_dir) if data_dir else settings.data_dir
    health_file = base_dir / "metrics" / f"{service}_health.json"
    if health_file.is_file():
        data = json.loads(health_file.read_text(encoding="utf-8"))
        return {
            "status": data.get("status", "healthy"),
            "checks": data.get("checks", {}),
        }
    return {"status": "healthy", "checks": {"synthetic": "ok"}}


if __name__ == "__main__":
    mcp.run(transport="stdio")
