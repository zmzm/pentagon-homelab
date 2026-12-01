# Native FlowForge execution integration

Implemented and locally tested, **not deployed**. Active approval/result transport:
Telegram. Matrix files remain historical compatibility and shared implementation
used by the Telegram subclass; no Matrix deployment or event was performed.

## Changes and compatibility

FlowForge commit `120e4a77b90b91ce49a0979cb8b0ee3d2b914b0d` introduces execution
API 2, native request→attempt association and optional historic result fields.
Its service stores only request/process metadata, uses `Execution.run_task` and
shared CLI locks, and projects task results from native history. It never schedules
or automatically repeats retained requests. Source/input checks remain in place.
No second runner/stage/checkpoint/recovery engine was introduced.

Homelab commits:

- `6beecec`: pre-implementation [ownership/consumer map](../apps/flowforge/execution-boundary.md).
- `a1597a5`: approval-bound durable submission identity, API 2 client and read-only
  reconciliation, Telegram delivery/unknown-result presentation, shared deadline.
- `73c439b`: explicit pre-acceptance rejection distinguished from uncertain dispatch;
  rejected requests do not start Telegram polling for nonexistent runs.
- The deployment/configuration cleanup commit containing this report removes
  `apps/flowforge/execution.py` and its old implementation tests, switches the
  executor image command to FlowForge's native service, and pins the compatible
  external revision. The new native behavior tests live in FlowForge.

Hermes arguments and execution IDs remain stable. Gateway still checks exact
stored action/session, consumes approval and records audit before sending.
Unconfirmed sends retain their lookup ID without replay. Telegram has independent
delivery claims/frozen results; delivery failure never changes native task state.
API 1 cannot accept new dispatches from this client; API 2 refuses the former
keyless client. Old schema 1 IDs/results remain readable as archives, while old
RUNNING records are explicitly uncertain and never rewritten. New schema 2 records
must be retained for deduplication and require the API 2 reader on rollback.
Planning, approval/audit, native task state and delivery records remain distinct.

See the [version pin](../apps/flowforge/execution-version.json) and
[future rollout/rollback procedure](../apps/flowforge/README.md#compatible-versions-and-future-rollout).
Review/drain work, back up retained stores, select the committed FlowForge revision,
then deploy executor → gateway → Telegram relay under separate authorization.
Pause new approvals during the incompatible mixed-version window. Do not reset
consumed claims, delete state or roll back to the old executor reader with schema 2
records. Reload Hermes only when applying its updated tool description.

## Verification evidence

| Check | Result and scope |
| --- | --- |
| FlowForge `.venv/bin/python scripts/check.py` in an isolated source copy with committed `steps.json` | Passed Ruff lint/format, mypy (22 modules), compilation and **209 tests**. Application/test source bytes match the implementation commit; only the user's unrelated workflow/model edit was replaced in this disposable copy. No real OpenCode/provider/task calls. |
| FlowForge new `tests.test_service` against the working-tree configuration | **13 tests passed**: exact project/task, HTTP auth/input rejection, changed approved source/config, request deduplication/key conflict, both API/CLI lock directions, native-history result after later CLI attempt/config change, no replay after restart/lost response, interrupted process, inherited singleton fencing, child credential stripping and legacy reads. |
| Full FlowForge suite in the original dirty checkout | Earlier run: 207 passed, 1 failed. Existing `steps.json` chooses `deepseek/deepseek-flash`, while `test_two_external_projects_run_with_shared_library_and_absolute_outputs` expects `zai-coding-plan/glm-5.3-flash`. User edit preserved. The final complete implementation passes all 209 tests with committed workflow in the isolated copy. |
| Gateway `npm ci --offline --ignore-scripts`, `npm run check` | Passed lint, formatting and **186 tests**. Includes durable consume-before-send/audit, lost response/retained ID, refusal of API 1, rejection versus 5xx uncertainty, native outcome presentation and Telegram delivery/no-replay failure paths. Also preserves existing historical Matrix compatibility tests. HTTP/provider/Docker/Telegram effects are fixtures. Knowledge Router tests use temporary projections, not production index rebuilds. |
| `python3 -m unittest discover -s apps/flowforge -p 'test_*.py'` | **20 tests passed**, including isolated planner/source/queue restrictions, inspector and native-service deployment boundary. Native execution behavior tests moved to FlowForge. |
| `docker compose config --quiet` | Passed, including final Compose edits; expanded secrets were not printed. Shape/interpolation only, not runtime isolation or availability. |
| `python3 -m py_compile apps/hermes/gateway_mcp.py` | Passed; bridge change is description-only, with stable arguments/schema. |
| Host Hermes MCP test suite | **Unavailable**: host Python lacks `pydantic`. Installed-image fallback unavailable because this session has OS-level Docker socket permission denial. No sudo/security bypass attempted. Actual SDK registration was not verified. |
| `git diff --check` in both repositories | Passed. |

The first sandboxed HTTP fixture checks were blocked by socket permissions;
successful fixture suites ran through the normal approved escalation mechanism.
FlowForge writes/commits also required escalation because its checkout is outside
the initial writable roots; homelab `.git` writes required it as well. No OS
permissions or security boundaries were weakened.

Preserved unrelated user changes: homelab's two `DEEPSEEK_API_KEY` additions in
Compose, and FlowForge's `steps.json`. Neither is included in these commits.
Production request/queue/delivery data was not migrated, deleted or reset.

## Limits

No service deployment/restart, real task, paid model call, Telegram/Matrix event,
session reset or production index rebuild. No live approval, application recovery,
provider behavior, container UID/capability enforcement or external reachability
acceptance was performed. Root-supervisor/worker isolation is retained by code
and Compose and checked with fixtures/static boundaries, not a deployed-container
security test. The source hash binds task bytes, not an immutable full workspace.

## Execution summary

Two non-recursive read-only explorer workstreams were used: FlowForge native
execution/CLI and homelab integration/shared guidance. Both used configured
`gpt-6-luna` explorer agents. The primary agent owned decisions, all implementation,
tests, compatibility assessment and commits. Follow-up source reads verified
critical lock/persistence contracts and supplied edit context; no runtime research
or implementation was delegated. Repeated checks followed new changes, typing/lint
fixes, sandbox socket denial, or the pre-existing dirty-workflow test conflict.
