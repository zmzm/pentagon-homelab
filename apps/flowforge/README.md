# FlowForge planning API

This adapter exposes the existing FlowForge runner without changing its source, production
queue or timers. It supports one workflow: `task-analysis`, using the existing `concept`
and `grounded` steps and existing planning-agent prompts/model choices. It never includes
the `execution` step.

Files over 16 MiB are omitted with an explicit snapshot manifest; total copied source is capped at 128 MiB.

The source Mentory repository, source task queue and required FlowForge modules
are mounted read-only. The central library’s `concept-plan` and `grounded-hard`
agent files are mounted, under `/source/planning-agents`; project agent copies are
not used. Set `FLOWFORGE_AGENT_LIBRARY_PATH` to the imported private FlowForge library
(default `/home/pentagon-admin/.config/flowforge/library`). No execution-agent
definitions, complete `.env` files, or project plugins are mounted as runner resources.
Each accepted run copies the tracked working-tree files into a private snapshot under
`data/flowforge-api/<run-id>/project`, copies the selected task, and creates a private
planning-only task queue. Source files in that snapshot are read-only too; only its plan
output directory is writable. OpenCode permissions allow only planning outputs, reading/
searching and the existing Knowledge Router wrapper. No production queue status is changed.

The adapter mounts the FlowForge Python modules, central planning agents, task queue
and steps config, not the
FlowForge `.env` or unrelated credentials. It receives only its API token and GLM key;
the API token is removed from the planning child environment. Project plugins and execution
agents are not copied. Serena is disabled in the isolated snapshot; grounding uses ordinary
code reading/search rather than a semantic MCP backend. Existing production configuration
and Serena setup are unchanged.

No planner, pipeline, generic agent runtime, scheduler or task bus is implemented here.
The only new state is a bounded-input HTTP run wrapper around `pipeline_runner.run_selected_task`.

The runner receives an explicit `RuntimeContext` for the private snapshot, queue,
workflow and log directory, with a 900-second timeout. No project environment variables
are changed to select a job. Its compatibility execution mode intentionally retains
the native `OPENCODE_CONFIG_CONTENT` permission overrides: the registered production
project and central default three-step workflow are never selected by a worker. The
private workflow, task step selection and agents are rechecked before execution;
missing private configuration or an execution step fails closed. Execution uses the
shared canonical workspace/queue locks in addition to the adapter’s single-run state.

HTTP/MCP response fields and stored `status.json` records are unchanged. Existing
private run records remain readable; interrupted runs are still failed for review
without replay. The gateway, approval checks, relay and sanitization contract do not
change. A missing central planning agent is an explicit preparation failure, with
no fallback to Mentory’s old agent directory.

## API

All endpoints require the independent `FLOWFORGE_TOKEN` bearer credential and are internal.

- GET `/tasks`: eligible tasks, source content hashes and FlowForge's next eligible task.
  Selection preserves its existing month gate; future tasks require an explicit ID.
- POST `/run`: `{workflow:"task-analysis",input:{project:"mentory",task_id,task_sha256,context?}}`.
  Context is a concise Knowledge Router excerpt/summary (max 5000 characters).
- GET `/runs/:id`: `RUNNING`, `DONE` or `FAILED`, plus completed planning outputs.

The content hash binds the approved request to the exact source task. A changed task fails
before snapshotting or execution. One run can execute at a time; there is no waiting queue.
Each step has a 15-minute timeout. The HTTP call acknowledges a run promptly; clients read
its status rather than holding a long tool call open. Interrupted runs are marked failed
for review and never replayed automatically. Plans are at most 40 KB each in API results.

The gateway classifies submission as CONFIRM and task/status reads as READ. The trusted
Matrix approval listener executes approved requests and polls their specific run, delivering
completed plans to the same room as full UTF-8 Markdown attachments plus one deterministic
completion notice. Attachments use only the gateway-redacted API response; raw files in
this adapter's state directory are never attached. Incomplete delivery retains complete
available sanitized text and a failure record in relay state, with a bounded text fallback.
See [delivery, retries and recovery](../hermes/README.md#planning-result-delivery).
An accepted run is not the same as a completed plan.

## Verification

```bash
python3 -m unittest discover -s apps/flowforge -p 'test_*.py'
```

The planning tests cover input/path/hash boundaries, private snapshot isolation, restart
handling, central agent selection, fail-closed planning selection, canonical lock
conflicts, and the actual existing FlowForge runner with its process boundary mocked.
An isolated subprocess copies exactly the Python modules declared in Compose and
runs two private jobs with stale production environment values, checking 900-second
timeouts and preserved step models. It does not mount real queues or call a model. The
real-runner integration test requires the sibling FlowForge checkout; otherwise it skips.
The native container preflight additionally checks the actual OpenCode agent tool inventory,
reads the selected task and saves/removes diagnostic files through the real tools for both
planning agents, and verifies outside reads, undesignated file writes and arbitrary shell
commands are denied. The preflight uses a separate OpenCode data directory so its debug
commands cannot share the live session database. It invokes no LLM:

```bash
cd apps/hermes
docker compose exec -T flowforge-api python3 - < ../../scripts/verify_flowforge_preflight.py
```

Default-deny is declared globally. Scoped rules are repeated at agent level without another
`*` rule: OpenCode's merge of agent Markdown/runtime settings can append that duplicate
wildcard after the path allowances and hide read/write/edit tools. Configuration parsing
alone does not catch that failure; the native preflight exercises the effective tools.
Read rules are evaluated relative to the project. The read tool is enabled while
`external_directory` constrains absolute access to the snapshot and the two knowledge
directories; the preflight checks both allowed and denied real reads.
Live GLM planning requires user approval of a concrete task in Matrix.

OpenCode runtime overrides and output-path permission rules follow its
[configuration](https://opencode.ai/docs/config/) and
[permission documentation](https://opencode.ai/docs/permissions/).

## Applying this update

The adapter image contains adapter.py, while Compose mounts the engine and its
dependencies. Updating only the engine file is insufficient. The module mounts are
`pipeline_runner.py`, `flowforge_config.py`, `flowforge_storage.py` and
`flowforge_status.py`; keep this set aligned with the runner’s compatibility path.
The isolated mounted-module test checks that dependency boundary.

Before a separately authorized rollout, ensure the central planning-agent files
exist and run `docker compose config --quiet` from apps/hermes. Rebuild/recreate only
flowforge-api according to the repository rollout procedure, preserving all state
and allowing any active planning/delivery work to finish. Run the native planning
preflight after rollout; unit tests do not establish deployed OpenCode tool behavior.
No production task, approval, paid planning call or Matrix event is required for the
source/unit checks above.

## Hermes operational knowledge

The searchable operator/agent runbook is in
[Hermes's FlowForge guidance](../hermes/README.md#flowforge-task-analysis-isolated-planning-and-approvals).
That README is part of the existing homelab knowledge allowlist; this adapter README
is not followed automatically by the projection. Refresh the existing homelab
snapshot after changing the runbook, then verify a `project="homelab"` retrieval
with original source citations. No new source allowlist, native skill, tool or
permission is needed.

The adapter was rebuilt/recreated on 2026-10-26. Gateway task listing and the native
OpenCode tool preflight passed; the production queue and prior run records were
unchanged. No model call or live Matrix attachment test was part of that rollout.

## Read-only project inspector

`inspector.py` is a separate service in the same image, never part of the planning
worker. It delegates to FlowForge project discovery/resolution, agent catalog,
named workflow loading, project status, CLI preflight and `sync(dry_run=True)`.
It does not run the CLI dispatcher, tasks, sync apply or reset. Authenticated GET
endpoints are `/projects` and `/projects/:id` with optional `/catalog`, `/status`,
`/doctor` or `/sync-preview`. Project IDs must be exact allowlisted identifiers.
Both `FLOWFORGE_READ_PROJECTS` and gateway `flowforgeReadProjects` must permit the
project. Host workflows are metadata, never new execution grants.

Compose keeps it on the internal upstream network with a read-only filesystem,
no model/notification/planning credentials and no writable state or Docker socket.
`FLOWFORGE_INSPECT_TOKEN` is independent of the planning token. Its children
inherit only configuration paths/project allowlist and basic environment, with
bytecode disabled. Each child has a 20-second deadline and outputs at most 120 KB.
Catalogs fail above 100 agents/workflows; status/previews explicitly bound windows.
Exceptions become safe codes; no raw stack trace is returned.

The reader mounts registered project configs, workflows and the central library
at their native absolute paths, along with selected project/source/state roots.
No entire FlowForge config/home directory is mounted: `notifications.env`, config
backups and the private OpenCode database stay outside. The native FlowForge
checkout is mounted read-only so atomic replacements of its legacy JSONL queue
remain visible; its top-level `.env` is masked with `/dev/null`. This gives the
reader filesystem access to that checkout, including its source/logs; the API
exposes only selected metadata. The planning worker receives none of these new
mounts. Do not place unrelated credentials in these configured source roots.

Before rollout, verify all source roots and the empty `workflows` directory exist
and belong to the service operator. The workflows bind disables Docker's automatic
host-directory creation. The bundled `inspection-defaults.json` contains empty
defaults, matching a host installation without `config.json`. **If the host has
central defaults, set `FLOWFORGE_DEFAULTS_FILE` to that exact file**; otherwise
the reader would resolve different settings. Keep the central library mount at
the `agents_dir` selected by those configs. Other registered projects require
explicit read-only source/queue/artifact mounts at their native paths and both
allowlist changes; registration alone grants no inspection access.

Directory-source state uses a directory bind so atomic queue replacements are
visible. No host lock namespace or session DB is mounted, so status deliberately
reports lock/session observation unavailable. Doctor checks only the inspection
environment, not the production runner's credentials, session health or model
execution. It does not establish a sandbox for host OpenCode executions. The binary is mounted
both at the installed command path and its configured native path for preflight.

The inspector writes no persisted records and reads current queues without
recovery/migration. New APIs/MCP tools and policy/configuration are additive;
the strict old gateway/broker policy readers require removing `flowforgeReadProjects`
on rollback. Planning approvals, task hashes, private run records and Matrix
delivery contracts remain unchanged. See [Hermes guidance](../hermes/README.md#flowforge-project-inspection)
for tool selection, deployment and compatibility. This inspector extension was
deployed on 2026-10-26 after user authorization; native registration and all six
read-only MCP calls passed. Mentory doctor passed with no issues. The deployment
also updated the broker because it shares the strict policy reader with gateway.
See [deployment evidence](../../reports/2026-10-26-flowforge-read-inspection.md).

`test_inspector.py` exercises real FlowForge readers in temporary projects,
HTTP authentication/read-only routes, bounds, safe failures, token stripping and
the exact module mount set in an isolated subprocess. Hash comparisons check
that reads/previews neither alter queues nor create state/artifacts. The external
FlowForge checkout is required for integration tests; no model is called.

## Current central-library integration

The planning container receives the two selected agent definitions plus their shared
resources and reference map. Each job relocates those resources into its private
snapshot, replaces host-only Node/cache paths with container paths, and removes
source-agent permission declarations before applying the adapter's scoped policy.
No execution agent is copied. The native preflight checks actual Knowledge Router
retrieval through the scoped wrapper as well as the existing output/read boundaries.

The inspector requires `FLOWFORGE_READ_PROJECTS` and a registered project. Mentory's
JSONL registration points to the local FlowForge `tasks.jsonl` and `steps.json`;
inspection never applies sync or runs queued tasks. Use the native Linux OpenCode
binary for `OPENCODE_BINARY`, rather than its npm Node.js launcher.

Activation on 2026-11-28 registered Mentory against the local 144-row JSONL queue
and started only `flowforge-api` and `flowforge-inspect`. Eight read-only operations
passed through Hermes's actual bridge/gateway, host doctor passed, all 19 adapter/
inspector tests passed, and native registration confirmed the existing fifteen MCP
tools for CLI, Telegram and cron. The native planning preflight verified designated
plan writes, denied outside reads/undesignated writes/arbitrary shell, and performed
Knowledge Router retrieval without a model call. OpenCode 1.19 checks edit paths
relative to the worktree, so the two designated outputs have explicit relative
allowances alongside their absolute forms. The queue remains 112 done / 32 todo;
no planning request, approval, message or paid model execution was submitted.

## Approved production execution

FlowForge owns task execution and native state. `flowforge-execute` remains an
isolated container, but runs `python3 -m flowforge_service` from the external
read-only FlowForge checkout. Homelab contains its Dockerfile/Compose configuration
and gateway client; it no longer implements the supervisor, runner wrapper or
task outcome tracking. See the [ownership and consumer map](execution-boundary.md).

The path is user → Hermes → gateway approval → FlowForge native execution →
gateway → **Telegram relay** → user. Matrix is not an active transport; its old
records/readers are retained for historical compatibility. Telegram currently
inherits reconciliation and rendering helpers from historically named
`matrix-approvals.mjs`/`matrix-approval-messages.mjs`; changes there also affect
the active Telegram path.

The existing Hermes tool arguments remain unchanged:

```json
{
  "workflow": "task-execution",
  "input": {
    "project": "mentory",
    "task_id": "explicit-task-id",
    "task_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "fresh_session": false
  }
}
```

Gateway validates policy, project/task/hash and optional strict boolean, persists
the exact action/session for approval, and consumes approval before dispatch.
It also persists `submission:{request_id:<approval UUID>,run_id:execution-<UUID>}`
before sending. These fields are integration/audit evidence, not task state.
The internal client checks authenticated `/health` for `api_version:2`, then sends
the stored UUID as `request_id`. It never falls back to the old executor or retries
an uncertain write. A matching key/payload returns the existing run in FlowForge;
the same key with changed payload is rejected.

Lost responses leave gateway `UNCERTAIN` and `EXECUTION_SUBMISSION_UNCERTAIN`,
with the deterministic ID retained. A crash leaving `CONSUMED` also retains
`submission`. `/approvals/:id/workflow` and `flowforge_get_run` read that ID;
neither sends another execution request. A missing run or upstream read error is
not permission to replay. A capability-check failure before POST or an explicit
API 2 HTTP 400/401/403/404/409 rejection marks `submission.status:rejected`, without
polling a nonexistent run. HTTP 5xx and invalid/lost responses remain uncertain;
arbitrary upstream error bodies are never exposed. Telegram polls the read path and freezes sanitized
result notices separately; notification failure cannot change the native result.

### Native execution and isolation

FlowForge validates the source hash/path and executable task status both at intake
and under the native execution lease. It also checks the intake execution-input
fingerprint before worker dispatch. The source hash binds task bytes, not a frozen
workspace/library snapshot. API and CLI share `Execution.open/run_task`, native
workspace → queue → runs locks, preflight, attempt history and checkpoints. Only
an explicit new approved request can ask the engine to resume failed work; a
supervisor restart never recovers the queue or re-executes retained requests.

FlowForge's schema 2 record stores only request/process metadata and the original
native queue locator. Native attempt start/history carry the request association.
Read-time result projection uses that history even after a later CLI attempt or
project reconfiguration. No independent task progress/queue/checkpoint copy exists
in the service record.

Keep the executor's writable workspace/queue/run/cache mounts and independent
`FLOWFORGE_EXECUTION_TOKEN`. The planner retains its private snapshot/queue,
read-only production sources, planning-only workflow and separate token. No Docker
socket or approver credential is given to either service, gateway or Hermes.
The broker alone keeps this stack's Docker access. The root supervisor drops its
token before spawning UID/GID 1000 workers without supplementary groups; a shared
singleton descriptor fences a surviving worker. Canonical host lock paths and UID
1000 are shared with operator CLI. Existing opt-in Linux Serena child configuration
is retained. No permissions are added to the planner.

### Session strategy and execution diagnostics

Omitted or `false` `fresh_session` preserves native resume behavior. `true` requires
an explicitly selected failed task and starts its next native session fresh while
retaining checkpoints and workspace changes. It never resets a queue or changes
the selected model. Approval still binds the exact JSON arguments and session.

API responses keep `execution-<uuid>` IDs and RUNNING/DONE/FAILED for existing
Hermes/relay consumers, with additive `process_status`, `task_status` when available,
and `outcome_known`. Acceptance, process start and a native attempt are distinct.
DONE/FAILED with `outcome_known:true` comes from finalized native attempt history.
Interrupted/unknown process outcomes use compatibility FAILED with
`outcome_known:false` and review codes: this does **not** prove task failure.
Telegram explicitly reports an unknown outcome rather than asserting task failure.
An explicit worker rejection reports `process_status:rejected`, without an attempt.

Counts and safe diagnostics are derived at read time. `attempt_id`, `session_id`
and failed-stage IDs are allowlisted/bounded; pipeline failures retain
`EXECUTION_PIPELINE_FAILED` and fixed summaries. The native engine has no typed
terminal cause, so provider/tool error text is not parsed to invent one. New service
responses do not retain the old optional recent-tool-error buffer or export raw
logs, exception text, agent prompts or production report bodies. `outputs:{}` keeps
the existing execution contract; reports remain native FlowForge artifacts.
Native logs/history and process exit codes are separate evidence. Process exit 0
alone cannot prove task success, and process interruption cannot override a
confirmed native result.

### Retained records and migration

Preserve `data/flowforge-execute`, native queues/history/runs, gateway approval/audit,
Telegram delivery state and Hermes state. No migration deletes or rewrites old
execution records. FlowForge API 2 reads schema 1 `execution-*.json` archives at
the same GET endpoint: old DONE/FAILED retains existing results/diagnostics; old
RUNNING is returned as review-required, with `legacy_status:RUNNING`,
`process_status:unknown`, `outcome_known:false`. It is not asserted live and the
stored file stays untouched. Old IDs in gateway outcomes and pending Telegram
deliveries therefore remain readable. Schema 2 request records must be retained
for deduplication; native history must be retained for their authoritative results.

Approvals, audits, planning records and frozen delivery snapshots retain their
formats. Existing pending approvals acquire the internal key only when consumed;
already consumed claims are never reset or automatically resubmitted. Old claims
without an accepted ID remain operator-review cases. Unknown/corrupt request
versions fail closed. No active processes are switched by this code change.

### Compatible versions and future rollout

This client requires FlowForge **execution API 2**, including its request-aware
native engine and schema 1 archive reader. The exact minimum committed FlowForge
revision is recorded in [the compatibility pin](execution-version.json). Deploy
the complete revision (not just the service module); the CLI JSON envelope remains
version 1 and old native history rows remain valid. The executor image deliberately
uses the read-only `/runner` source mount, so pin that checkout to the recorded
revision or a reviewed compatible descendant. `/health` is the runtime capability
check; it does not prove a task can complete.

Future deployment, requiring separate authorization:

1. Review/drain existing execution and planning processes and pending/consumed
   approvals; back up all retained stores. Do not copy or reset execution claims.
2. Select the committed compatible FlowForge checkout, preserve its native paths,
   UID and shared lock namespace; keep old request/native state mounted. Do not
   change a source mount underneath an active worker.
3. Build/recreate only `flowforge-execute` to use the native module. During the
   cutover pause new approvals: the old gateway omits the required key and is
   rejected by API 2. The new gateway refuses API 1 before POST.
4. Build/recreate `pentagon-gateway` and `telegram-approvals`; reload Hermes only
   if updating its bridge description. Preserve relay offsets, delivery claims,
   gateway approvals/audit and all tokens. Matrix deployment is not part of this
   topology. No planner permission expansion or broker change is required.
5. Verify Compose quietly, API 2 capability, archival/current status reads and
   safe logs. A real task or Telegram event requires its own authorization.

Rollback cannot replace the API 2 reader with schema 1 `execution.py` while schema
2 records exist in its store. Keep API 2 available for retained-result reads and
settle active/uncertain work first. Downgrading gateway does not restore dispatch
compatibility (old clients have no key). Prefer disabling new submissions over
resetting claims, restoring stale state or replaying an uncertain request.

Execution behavior tests now belong to FlowForge `tests/test_service.py` and its
native CLI/engine suites. Homelab checks the gateway approval/uncertainty boundary,
Telegram no-replay delivery, planner isolation and deployment configuration.
Local verification proves only those fixtures; no deployment or live acceptance
is implied.
