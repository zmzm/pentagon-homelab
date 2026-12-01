# FlowForge execution boundary

Code assessment before implementation (2026-12-01); no deployment implied.

| Entity | Current owner | Target owner | Source of truth |
| --- | --- | --- | --- |
| Task and queue | FlowForge | FlowForge | Native `tasks.jsonl` |
| Attempt, stages, checkpoints | FlowForge; executor also asserts terminal task outcome | FlowForge | Native attempt history and current task |
| Background process and attempt association | Homelab `execution.py` | FlowForge service interface | Request/process record linked to native attempt |
| Approval and audit | Gateway | Gateway | Approval JSON, append-only audit |
| Result delivery | Matrix/Telegram relay and gateway read endpoint | Relay/gateway | Relay delivery claims and frozen sanitized result |

`Execution.open/run_task` already owns canonical workspace/queue/runs locks,
preflight, stale queue recovery and attempt history. The foreground machine CLI
has explicit project/task selection and status; `docs/hermes.md` recommends an
external process manager. Neither repository has a reusable durable process
manager with request deduplication and lookup after a lost response. An internal
FlowForge async service is therefore needed for the existing gateway topology.

The old facade does not implement a second pipeline. Its task outcome fields,
batch completion interpretation and recovery labels nevertheless form a second
authority for execution. Keep intake, durable request identity, process ownership,
no-replay claims and attempt linkage; derive task outcome from native evidence.
Keep the executor container for its writable workspace and separate token.

## Consumers and retained records

- Hermes MCP `flowforge_run/get_run` and gateway HTTP routes retain arguments,
  `execution-<uuid>` IDs and RUNNING/DONE/FAILED presentation states.
- Gateway retains exact stored action/session, consumed approvals, audit and
  outcome/run linkage. Add an internal stable submission key from approval UUID;
  do not add a user-controlled MCP argument or reset consumed claims.
- Both Matrix and the currently configured Telegram relay read gateway workflow
  results. Preserve `executionAttempted`, pending deliveries and frozen results;
  delivery retries only read a run and never submit it again.
- Existing CLI/TUI/scheduled FlowForge clients retain the same locks and native
  execution behavior. Native history additions must be optional for old rows.
- `data/flowforge-execute/execution-*.json` schema 1 remains read-only archival
  evidence at the same endpoint. Terminal results remain readable. Old RUNNING
  means review required, not live or failed task proof. Never rewrite, replay or
  delete archival records as part of startup.
- New request/process records use schema 2; retain them indefinitely for key
  deduplication. Never copy queue, checkpoints or progress into those records.
- Planning records, native Hermes state, approval/audit and relay delivery stores
  remain separate. Existing active processes require an operator drain before
  future cutover; code changes do not switch them.

The service must bind its request to the native attempt before model dispatch,
read historic results by that association (even after later CLI runs), and expose
process interruption/unknown outcome separately from a confirmed native result.
An accepted request is durable before spawn; restart never spawns retained work.

Deployment versions, order, rollback constraints and validation evidence are
recorded alongside the implementation in the README. No index rebuild, runtime
restart, Matrix event or production execution belongs to this change.
