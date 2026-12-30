# PAIR – A2A Specialist Agent Design

## 1. Overview

PAIR delegates database-related incident investigations to a dedicated **Database Specialist Agent** using the **Agent-to-Agent (A2A) Protocol v1.0** (aligned with the official [A2A Python SDK v1.0 migration guide](https://a2aproject.github.io/a2a-python/docs/migrations/v1_0/)). The specialist runs as an independent A2A HTTP/JSON-RPC service (e.g., `http://localhost:8001`) with its own **Agent Card** and read-only access to database telemetry.

---

## 2. A2A 1.0 Agent Card & Discovery

- **Discovery Endpoint:** `GET /.well-known/agent-card.json` (served by the Database Specialist Agent).
- **Protocol Binding Declaration (`supportedInterfaces`):** Per A2A v1.0, the obsolete top-level `url`, `preferredTransport`, and `protocolVersion` fields are **not** used. Instead, endpoints are declared in `supportedInterfaces[]`, where each entry specifies `url`, `protocolBinding` (e.g., `"JSONRPC"`), and `protocolVersion` (`"1.0"`).
- **Standard A2A Fields vs. PAIR Application Data:** The Agent Card uses standard A2A v1.0 metadata (`name`, `description`, `version`, `supportedInterfaces`, `capabilities`, `defaultInputModes`, `defaultOutputModes`, `skills`), while the `investigate_db_incident` skill accepts and returns PAIR-specific structured JSON inside standard A2A `Part.data` payloads.

```json
{
  "name": "PAIR Database Specialist Agent",
  "description": "Investigates database-related production incidents including slow queries, connection pool exhaustion, lock contention, and replication lag.",
  "version": "1.0.0",
  "supportedInterfaces": [
    {
      "url": "http://localhost:8001",
      "protocolBinding": "JSONRPC",
      "protocolVersion": "1.0"
    }
  ],
  "capabilities": {
    "streaming": false,
    "pushNotifications": false
  },
  "defaultInputModes": ["application/json"],
  "defaultOutputModes": ["application/json"],
  "skills": [
    {
      "id": "investigate_db_incident",
      "name": "Database Incident Investigation",
      "description": "Analyzes slow query logs, DB connection metrics, and lock contention to identify database root causes."
    }
  ]
}
```

---

## 3. JSON-RPC 2.0 Communication & Task Lifecycle (A2A v1.0)

PAIR communicates with the Database Specialist Agent via **JSON-RPC 2.0** over HTTP (`POST /`) with the required version header:

```http
A2A-Version: 1.0
Content-Type: application/json
```

- **PascalCase Methods (v1.0):** `SendMessage`, `GetTask`, `ListTasks`, `CancelTask`, `SendStreamingMessage`, `SubscribeToTask`. (Legacy v0.3 slash-separated names like `message/send` and `tasks/cancel` are **not** used.)
- **Standard A2A v1.0 Task States (`TaskState` enum):**
  - `TASK_STATE_UNSPECIFIED`
  - `TASK_STATE_SUBMITTED`
  - `TASK_STATE_WORKING`
  - `TASK_STATE_INPUT_REQUIRED`
  - `TASK_STATE_AUTH_REQUIRED`
  - `TASK_STATE_COMPLETED`
  - `TASK_STATE_FAILED`
  - `TASK_STATE_CANCELED`
  - `TASK_STATE_REJECTED`
- **Role Enum:** `ROLE_USER` (client/orchestrator) and `ROLE_AGENT` (specialist).
- **Unified `Part` Type:** Uses Protobuf `oneof`-style fields (`text`, `raw`, `url`, or `data`) with **no** `kind` discriminator. `mediaType` is used instead of legacy `mimeType`.
- **Protocol Envelope vs. PAIR Data:**
  - **JSON-RPC / A2A protocol fields:** `jsonrpc`, `id`, `method`, `params.message`, `messageId`, `contextId`, `role`, `parts[].data`, `result.task`, `task.id`, `task.contextId`, `task.status.state`, `task.artifacts[].artifactId`.
  - **PAIR-specific application data:** All fields nested inside `parts[].data` (`incident_id`, `service`, `time_window`, `observed_symptoms`, `initial_evidence_ids`, `findings`, `likely_root_cause`, `confidence`, `supporting_evidence`).

### JSON-RPC Request Example (`SendMessage`)

`messageId`, `contextId`, `role`, and `parts` reside strictly inside `params.message` (top-level `contextId` or `taskId` inside `params` is invalid in v1.0 and returns `-32602`).

```json
{
  "jsonrpc": "2.0",
  "id": "req-inc-002-db",
  "method": "SendMessage",
  "params": {
    "message": {
      "messageId": "msg-550e8400-e29b-41d4-a716-446655440001",
      "contextId": "ctx-inc-002",
      "role": "ROLE_USER",
      "parts": [
        {
          "mediaType": "application/json",
          "data": {
            "incident_id": "INC-002",
            "service": "orders-service",
            "time_window": {
              "start": "2026-12-29T10:00:00Z",
              "end": "2026-12-29T10:30:00Z"
            },
            "observed_symptoms": ["HTTP 504 timeouts", "psycopg2 pool exhausted"],
            "initial_evidence_ids": ["log-101", "metric-db-conn-01"]
          }
        }
      ]
    }
  }
}
```

### JSON-RPC Response Example (`SendMessage` returning `result.task`)

```json
{
  "jsonrpc": "2.0",
  "id": "req-inc-002-db",
  "result": {
    "task": {
      "id": "task-inc-002-db",
      "contextId": "ctx-inc-002",
      "status": {
        "state": "TASK_STATE_COMPLETED"
      },
      "artifacts": [
        {
          "artifactId": "db-findings-inc-002",
          "parts": [
            {
              "mediaType": "application/json",
              "data": {
                "findings": [
                  "Connection pool utilization reached 100% (100/100) at 10:12:00Z.",
                  "Unindexed SELECT on orders.customer_id averaged 4.8s per query."
                ],
                "likely_root_cause": "Missing index on orders.customer_id causing connection pool exhaustion under load.",
                "confidence": 0.91,
                "supporting_evidence": ["log-101", "metric-db-conn-01", "slow-query-44"]
              }
            }
          ]
        }
      ]
    }
  }
}
```

### Task Cancellation Example (`CancelTask`)

If the task exceeds its 30-second timeout, PAIR sends `CancelTask`:

```json
{
  "jsonrpc": "2.0",
  "id": "req-cancel-inc-002-db",
  "method": "CancelTask",
  "params": {
    "id": "task-inc-002-db"
  }
}
```

---

## 4. Timeout, Error Handling, and Least Privilege

- **Timeout:** **30 seconds** per A2A task. If exceeded, PAIR issues `CancelTask`, logs `A2A_TIMEOUT` to SQLite, and continues with available evidence.
- **Error Handling:** If the specialist is unreachable, returns a JSON-RPC error object, or returns `status.state` of `TASK_STATE_FAILED` / `TASK_STATE_REJECTED`, PAIR logs the error and falls back to general log/metric analysis.
- **Independent Process & MCP Client Connectivity:**
  - The main PAIR orchestrator invokes the specialist strictly via A2A v1.0 JSON-RPC (never via an in-process function call).
  - Because it runs as an **independent process**, the Database Specialist establishes its **own MCP client connection** to the `Logs and Metrics MCP Server`, managing its own connection configuration, lifecycle (connect/disconnect), timeout, graceful cleanup, and error handling.
- **Least Privilege:** The Database Specialist Agent has strictly **read-only** access to telemetry tools (`fetch_logs`, `query_metrics`, `get_service_health`) and **no** connection, configuration, or access to `Deployment MCP Server` or `rollback`.
