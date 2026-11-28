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

`execution.py` is a separate authenticated service, exposed through the existing
`flowforge_run` tool as `workflow: task-execution`. Unlike task-analysis, it runs
the production batch engine and may modify Mentory and its real queue. One exact
`project`, `task_id` and current `task_sha256` are required; arbitrary paths,
commands, workflow overrides and extra context are rejected. To execute next,
Hermes resolves the task list's next_task before requesting approval.

The gateway requires CONFIRM; the Telegram prompt names repository/queue changes
and model usage. Existing durable consume-before-execute authorization remains
unchanged. A separate token and service endpoint keep execution out of the read-only
planner/inspector. Execution IDs have an `execution-` prefix; existing planning
UUIDs remain valid. The existing get-run tool and approval result polling route
to the appropriate service. Execution delivery is a terminal summary, without
requiring planning attachments. Existing planning delivery records remain readable.

The worker delegates to headless_runner.run_batch with Execution and one task.
It retains normal checkpoints/resume, task outputs, history, source fingerprints,
timeouts and failure behavior. No retries are introduced. A durable worker claim
prevents replay; interrupted workers remain failed for review. The service and
child share a singleton lock; workspace/queue lock files are bind-mounted from
the host's canonical lock namespace so host CLI workers cannot race this worker.

The supervisor owns one condition-driven reaper thread. It blocks in the worker's
process wait without holding the submission lock, even when no HTTP requests
arrive. After exit it preserves `DONE`/`FAILED` records; only a still-`RUNNING`
record becomes `FAILED` with `EXECUTION_INTERRUPTED_REVIEW_REQUIRED`. Exit codes
are logged separately and never establish task success. Record reconciliation
uses the existing file transaction and atomic writer. Completed handles are
removed before another submission is allowed; reconciliation storage errors
block further submissions until operator review/restart.

Shutdown rejects new executions, sends SIGTERM to the active worker process
group, waits up to 15 seconds, then uses SIGKILL if needed. It joins the reaper
before releasing the singleton lock. The worker still inherits that lock FD to
fence a replacement supervisor if its parent dies. These changes preserve the
version-1 records and HTTP fields consumed by gateway polling and retained runs;
they do not replay interrupted tasks. Tests use disposable local Python workers,
including zero-exit failure and interruption cases; production acceptance requires
a separately authorized deployment.

Production queue storage is in the registered project's state directory. The local
FlowForge tasks.jsonl is a symlink to the same queue. Directory mounts observe
atomic replacements; the planner receives only a read-only queue mount. Source
runner/config/library/vault mounts stay read-only; only Mentory, queue/run state
and the coding index cache are writable to the execution service. No Docker socket
is added. Serena uses uvx in this service with the Linux workspace path, while
planning continues to disable Serena. No token or raw execution log is returned
in a run response.

Execution startup performs no task selection or model request. Use the existing
read-only task discovery and doctor tools first, then approve the exact execution
action in Telegram. The executor supplies Linux Serena MCP configuration through
OpenCode's child environment, rather than loading the project's obsolete macOS
command. uv and its caches belong to the executor; project OpenCode settings are
not rewritten. Engine snapshots still load all selected agents' native metadata.

The execution API supervisor runs separately by OS identity from its coding child.
The supervisor drops the internal API credential before launching UID/GID 1000
children with no supplementary groups. The container grants only the supervisor
the ownership/identity/signal capabilities needed for that transition. Coding
children cannot read the root supervisor's process environment. The executor
has no Docker socket, gateway token or approval credential.

### Session strategy and execution diagnostics

The existing `task-execution` input additionally accepts `fresh_session`, an
optional **JSON boolean**. Omitted or `false` keeps the runner's existing session
behavior. `true` requests `Execution.run_task(..., fresh_session=True)` for one
explicitly selected **failed** task. Strings, numbers, null and additional
configuration fields are rejected. Task-analysis rejects this field, including
false. The service checks failed status both at submission and under the engine
lease before execution; a changed status/hash is rejected rather than reset.
The engine retains checkpoint selection and workspace changes. This does not
reset tasks, change models/permissions, or introduce retries or a recovery workflow.

Example existing tool arguments (the task ID/hash must come from discovery):

```json
{
  "workflow": "task-execution",
  "input": {
    "project": "mentory",
    "task_id": "failed-task-id",
    "task_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "fresh_session": true
  }
}
```

Telegram and historical Matrix approval prompts state the session strategy even
when the field is omitted. The gateway stores the entire workflow/input and
compares canonical arguments, tool, original conversation session, APPROVED state
and expiry before durably consuming the approval. Thus project, task ID, source
hash, workflow and session strategy are bound together. Modifying the flag after
approval fails; the trusted relay executes the stored action. Omitted and explicit
false have equivalent engine behavior but remain distinct approved JSON payloads.
Old pending approvals with the omitted field remain valid for their original
payload. Missing approval creates only a pending review, never execution; invalid,
expired and consumed approvals cannot dispatch. There is no `task-resume` tool.

Submission still returns `success:true`, `status:RUNNING` and a run ID: this means
accepted, not completed. Read the terminal record using `flowforge_get_run` or
the relay's normal polling. Schema-version-1 records retain existing fields and
add optional `fresh_session` and `diagnostics`. Historical records without either
remain readable. Existing `EXECUTION_PIPELINE_FAILED` remains the pipeline error
code. Optional diagnostic fields are:

| Field in `diagnostics` | Evidence and bound |
| --- | --- |
| `failed_stage` | Failed RunResult stage mapped to the configured step ID, at most 100 identifier characters; absent when unavailable. |
| `terminal_category` | `pipeline_failed` for an engine failure result, `worker_exception` for an unexpected service/engine exception, or `execution_rejected` for an incomplete/rejected execution. Never derived from preceding tool errors. |
| `summary` | Fixed service-owned sentence for that category; no engine/provider error text. |
| `recent_tool_failure_categories` | Last five structured tool failures, each `permission_denied` or `tool_error`. Context only; recoverable errors can appear on DONE records. |
| `attempt_id` | Current engine result/run_start identifier, at most 200 identifier characters; absent before an attempt starts. |
| `session_id` | Current engine result/session event ID, restricted to `ses_`/`ses-` plus at most 96 identifier characters; absent when unavailable. |

The engine's current RunResult does **not** supply a typed terminal cause such as
provider failure, timeout, or invalid completion artifact, nor a sanitized terminal
summary. Those distinctions remain unavailable through this API. Human error text,
event ordering, raw logs and tool inputs are not parsed to invent a cause. The
relay independently bounds/allowlists diagnostic values and uses fixed summaries;
it never includes raw diagnostic messages or tracebacks in Telegram/Matrix notices.

Unexpected exceptions write a structured `execution_worker_exception` event into
the private per-run worker log. It includes exception class and the last 12 stack
locations (file basenames, function names and line numbers), excluding exception
messages, source lines, locals, environment, credentials and request/tool values.
Engine exceptions are translated before the batch runner can log their raw text;
batch error callbacks receive a fixed message. Native engine artifact/log storage
is still owned by FlowForge and is not exposed through this API.

| Worker exit code | Meaning |
| --- | --- |
| `0` | DONE persisted, exactly one task completed successfully. |
| `1` | FAILED persisted: pipeline failure or an expected execution rejection. |
| `2` | Unexpected exception, including claim/storage failure. A terminal record is persisted when possible; otherwise reconciliation remains authoritative. |

Terminal publication completes before worker exit. The supervisor waits/reaps
before reconciliation and preserves terminal records regardless of process code.
A zero exit without terminal state still becomes interrupted/review-required;
a non-zero exit cannot overwrite a persisted DONE. Signals may produce OS exit
codes outside this mapping. Failure to publish a terminal record never authorizes
replay. The reaper, singleton fencing, shutdown signals and single-active-execution
rules from `c7523b8` remain in place.

Compatibility/rollout: consumers are the Hermes MCP schema, gateway validator and
executor, execution service's v1 records, Telegram relay and historical Matrix
renderer. No migration changes approval claims, native Hermes state, queue/history,
or retained delivery records. Older service readers do not understand a true flag;
roll out the execution service before allowing new bridge requests. Do not roll
back the service while fresh-session RUNNING records exist; retain all claims and
settle active work first. Existing default request/response fields are unchanged.

The execution service's `/health` now reports `supports_fresh_session`. It also
rejects true requests with `FRESH_SESSION_UNSUPPORTED` before record creation or
worker effects if the mounted engine lacks the explicit keyword interface. The
configured read-only `/runner` mount must contain the updated FlowForge engine and
its structured tool-failure helper. A read-only signature inspection of the running
execution container on 2026-11-28 confirmed the required keyword and RunResult
fields. This establishes interface availability, not live execution acceptance.

Deployment prerequisites: preserve the independent tokens, private networks,
UID/GID isolation, canonical host execution locks and writable mount allowlists.
After separate deployment authorization and review of active/pending work, rebuild
only `flowforge-execute`, gateway and `telegram-approvals`, and reload Hermes for
its bridge/SOUL. Preserve their state volumes. No production restart, real task,
Telegram event or paid provider call is part of the regression tests here.
