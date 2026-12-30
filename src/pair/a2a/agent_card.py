from __future__ import annotations

from typing import Any


def build_agent_card(base_url: str = "http://localhost:8001") -> dict[str, Any]:
    """Build the A2A Protocol v1.0 Agent Card for the Database Specialist Agent."""
    return {
        "name": "PAIR Database Specialist Agent",
        "description": (
            "Investigates database-related production incidents including slow queries, "
            "connection pool exhaustion, lock contention, and replication lag."
        ),
        "version": "1.0.0",
        "supportedInterfaces": [
            {
                "url": base_url,
                "protocolBinding": "JSONRPC",
                "protocolVersion": "1.0",
            }
        ],
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
        },
        "defaultInputModes": ["application/json"],
        "defaultOutputModes": ["application/json"],
        "skills": [
            {
                "id": "investigate_db_incident",
                "name": "Database Incident Investigation",
                "description": (
                    "Analyzes slow query logs, DB connection metrics, and lock contention "
                    "to identify database root causes."
                ),
            }
        ],
    }
