# PAIR – MCP Server Design

## 1. Overview

PAIR uses the **Model Context Protocol (MCP)** to separate telemetry access from state-changing operations. Two independent local MCP servers run over `stdio` transport:
1. **Logs and Metrics MCP Server** (strictly **read-only**)
2. **Deployment MCP Server** (read-only `list_deploys` + approval-gated `rollback`)

---

## 2. Server 1: Logs and Metrics MCP Server (Read-Only)

**Boundary:** Reads only from simulated files in `data/logs/`, `data/metrics/`, and `data/incidents/`. Has **zero** write tools.

| Tool Name | Input Schema | Output Schema | Description |
|---|---|---|---|
| `fetch_logs` | `service: str`, `start_time: str`, `end_time: str`, `level: str \| None`, `limit: int = 100` | `logs: list[LogEntry]`, `truncated: bool` | Fetches filtered log entries for a service within a time window. |
| `query_metrics` | `service: str`, `metric_name: str`, `start_time: str`, `end_time: str` | `series: list[MetricPoint]`, `unit: str` | Queries time-series metrics (CPU, memory, latency, error_rate, DB connections). |
| `get_service_health` | `service: str` | `status: Literal["healthy", "degraded", "down"]`, `checks: dict` | Returns current simulated health status of the service. |

- **Validation:** Pydantic validates all inputs (`limit <= 500`, valid ISO-8601 timestamps, allow-listed `service` names).
- **Error Handling:** Returns structured MCP error (`INVALID_INPUT`, `SERVICE_NOT_FOUND`, `DATA_UNAVAILABLE`) without crashing.

---

## 3. Server 2: Deployment MCP Server (Read + Gated Write)

**Boundary:** Operates exclusively on simulated deployment state. Never touches real cloud, Kubernetes, or production infrastructure.

| Tool Name | Permission | Input Schema | Output Schema | Description |
|---|---|---|---|---|
| `list_deploys` | **Read-Only** | `service: str`, `limit: int = 10` | `deployments: list[DeployRecord]` | Lists recent deployments (version, timestamp, commit, status). |
| `rollback` | **Write (Gated)** | `incident_id: str`, `service: str`, `target_version: str`, `approval_id: str` | `success: bool`, `previous_version: str`, `current_version: str`, `timestamp: str` | Simulates rolling back a service to `target_version`. |

### Approval Record Schema

Every approval record in SQLite (`approvals` table) contains:
- `approval_id` (UUID)
- `incident_id`
- `service`
- `target_version`
- `approved_action` (`"rollback"`)
- `approver_identity` (must belong to a **configurable allow-list** of authorized simulated operator identities for local academic demonstration; a non-empty identity alone never establishes authorization, and this is **not** production authentication)
- `decision` (`"APPROVED"` | `"REJECTED"`)
- `approval_timestamp` (ISO-8601 UTC)
- `expiry_timestamp` (ISO-8601 UTC)
- `consumed` (`0` | `1`)

### Transaction Boundaries & Atomic Approval Consumption

To prevent inconsistent state or concurrent duplicate rollbacks:
1. **Shared SQLite Database:** Simulated deployment state (`deployments` table) is stored in the **same SQLite database** as `approvals` and `audit_logs` (seeded from `data/deployments/` at startup).
2. **Single Atomic Transaction:** `rollback` executes approval validation/consumption and the simulated deployment state update inside **one `BEGIN IMMEDIATE` SQLite transaction**:
   ```sql
   BEGIN IMMEDIATE;

   UPDATE approvals
   SET consumed = 1
   WHERE approval_id = ?
     AND incident_id = ?
     AND service = ?
     AND target_version = ?
     AND approved_action = 'rollback'
     AND decision = 'APPROVED'
     AND approver_identity IS NOT NULL
     AND TRIM(approver_identity) != ''
     AND consumed = 0
     AND expiry_timestamp > ?;
   ```
3. **Validation Gate:** Prior to committing, `approver_identity` is verified against the configured authorized demo operator allow-list (non-empty alone is insufficient). If the identity is missing, empty, or not in the allow-list — or if `rowcount != 1` (wrong `approval_id`/`incident_id`/`service`/`target_version`/`approved_action`, `decision != 'APPROVED'`, expired timestamp, or already consumed) — the server executes `ROLLBACK`, returns `APPROVAL_REQUIRED_OR_INVALID`, and logs a security event.
4. **Commit or Roll Back Together:** Only when `rowcount == 1` does the server update the simulated `deployments` row to `target_version`. If the deployment update fails for any reason, the entire transaction is rolled back (`ROLLBACK`) so `approvals.consumed` is not left in an inconsistent state. Only on full success does it `COMMIT`.
5. **Concurrency Protection:** `BEGIN IMMEDIATE` acquires a write lock up front in SQLite, preventing concurrent duplicate `rollback` requests from passing validation simultaneously.
