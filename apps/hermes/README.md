# Hermes personal runtime PoC

Hermes owns Telegram conversation, sessions, lightweight memory and new
conversational schedules. The gateway owns the stable tool API, permission policy and audit. Knowledge
Router owns retrieval; FlowForge owns planning/workflows. Production FlowForge timers,
monitoring and existing application services remain independent.

## Status

| Capability | Implementation and verification |
| --- | --- |
| Matrix + GLM | Historical deployment; Matrix is removed from the current agent Compose configuration. |
| Telegram | Telegram-only configuration and separate approval relay implemented; see the current setup below. Prior TG-04 evidence covers the former dual-platform deployment only. |
| Personal MCP tools | Fifteen tools registered through native CLI/Matrix/Telegram/cron selection. Gateway discovery and Vaultwarden inspection passed on 2026-11-25; FlowForge project inspection currently fails upstream. See [TG-04 evidence](../../reports/2026-11-25-hermes-telegram-tg04.md) and historical inspection acceptance below. |
| Service discovery | Deployed 2026-10-22: policy-backed configured tool coverage, with identifiers and informational restart levels; no Docker query or runtime health claim |
| Permissions | READ/AUTO_SAFE/CONFIRM/DENY; exact-action, durable single-use approvals; no model approver credential |
| Telegram approvals | Separate bot/relay verifies the configured private-chat user and exact prompt; gateway retains durable single-use execution claims. Live acceptance pending. |
| Knowledge Router | Existing router searches coding guidance, completed Mentory task records/history, and a separate allowlisted homelab documentation snapshot; homelab deployment/refresh is explicit |
| FlowForge | Planning-only API around existing runner, task hashes and read-only source snapshot; earlier live GLM run saved both plans in 633 seconds and verified text delivery; complete sanitized Markdown attachments deployed 2026-10-23, validated with isolated fixtures and read-only runtime checks |
| Scheduling | Live one-run health check survived restart, executed and delivered once to Matrix; job is now disabled |
| Voice, structured entity memory | Deferred |

The historical Matrix PoC shared `@homelab:pentagonlab.org` with monitoring at the user's request. Its private,
unencrypted **Hermes** room is `!LMCcDgGWyHMjEWvlWK:pentagonlab.org`, with
`@vladjik:pentagonlab.org` authorized. A dedicated account remains an optional later separation.
The host currently cannot enforce Docker memory limits; configured limits are advisory.

## Components and boundaries

```text
Telegram / GLM ← egress → Hermes → MCP stdio bridge → pentagon-gateway
Telegram approval bot ← egress → trusted approval listener ───────────────┘
                                      gateway ├─ Knowledge Router CLI + read-only vault
                                              ├─ private upstream → FlowForge planning API / read-only inspector
                                              └─ operations network → Docker broker
```

No new component publishes a host port. Hermes cannot reach the Docker operations network
or the FlowForge upstream network. The gateway has no internet egress. The approval listener
has only its own Telegram bot credential and the approver credential; neither the broker nor
FlowForge credential is in that listener. Hermes receives only GLM, its conversation-bot and gateway
credentials. It has no host checkout/home, SSH key, Docker socket or unrestricted shell.
Native file, terminal, code execution, browser, delegation and debugging tools are disabled;
Telegram/CLI/cron selections explicitly choose the personal MCP tools and selected native
memory/scheduling tools plus native skill discovery/loading. Verify effective selections
when upgrading Hermes.

Telegram adds only a dedicated bot credential and an outbound long-polling adapter.
Its model toolsets are `memory`, `session_search`, `clarify`, `mcp-personal` and
`homelab-skills-read`; the fifteen MCP tools and gateway approval policy are unchanged.
Telegram can manage native cron through model tools; administrative slash commands remain restricted.

Only the broker mounts Docker's socket. A `:ro` socket mount **does not prevent Docker API
writes**: the authenticated narrow handler and network isolation are the protection. This
trusted broker implements only allowlisted inspect/log/restart, never arbitrary paths,
container creation or exec. Do not connect untrusted containers to its network. It trusts
the gateway to enforce approval and durable write-audit policy.

The planning API has read-only source mounts, private plan output state and a GLM key. See
[FlowForge deployment boundaries](../flowforge/README.md). It does not use the production
FlowForge `.env` or mutate the production task queue.

## Configuration and deployment

From `apps/hermes`, use the private `.env` based on `.env.example` (mode 600).

- `HERMES_IMAGE`: pin the tested ARM64 image by digest after acceptance.
- `GLM_API_KEY`: GLM Coding Plan key. The example uses `zai`, `glm-5.3` and the global Coding Plan endpoint; change it for your account/model.
- `TELEGRAM_BOT_TOKEN`: the dedicated Hermes conversation bot.
- `TELEGRAM_APPROVAL_BOT_TOKEN`: a **different bot**, used only by the trusted relay.
- `TELEGRAM_ALLOWED_USERS`: positive numeric Telegram user IDs; private DMs only.
- `TELEGRAM_HOME_CHAT_ID`: one allowed user ID; private approvals and scheduled delivery destination.
- `GATEWAY_TOKEN`, `APPROVER_TOKEN`, `BROKER_TOKEN`, `FLOWFORGE_TOKEN`, `FLOWFORGE_INSPECT_TOKEN`: five distinct random tokens, at least 32 characters. Generate with `openssl rand -hex 32`.
- `DOCKER_GID`: host socket group from `stat -c %g /var/run/docker.sock` (984 on this host).
- `FLOWFORGE_URL`: `http://flowforge-api:8082`.
- `KNOWLEDGE_ROUTER_PATH`, `CODING_VAULT_PATH`, `FLOWFORGE_PATH`, `FLOWFORGE_AGENT_LIBRARY_PATH`, `MENTORY_PROJECT_PATH`, `OPENCODE_BINARY`: absolute host paths, documented in the example. Set `OPENCODE_BINARY` to the path returned by `command -v opencode` in the host shell.

Build the Mentory and homelab source projections using the refresh commands in
**Knowledge scope, audit and metrics** below before starting the gateway.
Create `data/hermes`, `data/pentagon-gateway`, `data/telegram-approvals` and
`data/flowforge-api`. The three custom-service state directories must be writable by
UID/GID 1000 with mode 700. Build the existing Knowledge Router with its own `npm ci` and
`npm run build`; its pure-JavaScript runtime dependencies and `dist` must be available.
Do not overwrite an existing `.env` with the example: it contains live credentials.

```bash
docker compose config --quiet
docker compose build pentagon-gateway telegram-approvals flowforge-api flowforge-inspect homelab-broker
docker compose up -d
docker compose ps
```

MCP SDK 2.x uses `MCPServer`; the bridge also supports v1's `FastMCP`. Hermes filters its
child-process environment: `mcp_servers.personal.env` explicitly forwards the gateway
token, URL and disposable Python cache path using native interpolation. A direct
bridge test alone misses this boundary.
Core configuration, identity and bridge files are read-only mounts.

## Telegram-only setup

Current agent Compose no longer requires or forwards Matrix settings. Other homelab
Matrix services and monitoring are independent and are not removed by this change.
The older Matrix and TG-02/TG-04 sections below describe historical deployments;
they do not override this Telegram-only setup.

Create **two different bots** with BotFather. Put both tokens privately in `.env`;
never share a token between Hermes and the approval relay: each bot has one poller.
Open both bots in the chosen user's private DM and press Start. Disable bot group
joining and inline mode and retain group privacy. Set `TELEGRAM_ALLOWED_USERS` and
`TELEGRAM_HOME_CHAT_ID` to the intended numeric user IDs, with the home ID included
in the allowed list. `TELEGRAM_HOME_CHANNEL` is pinned by Compose to that home ID
for native scheduled results. Telegram model tools now include `cronjob`; native
cron/admin slash commands remain blocked. Use a fresh user-controlled session
for new tool instructions. Existing Matrix-targeted cron jobs are retained and
must be individually reviewed; this change does not rewrite saved jobs.

The private `../pentagon-gateway/policy.json` is mounted by gateway and broker.
Create it from the template only when absent, then review local rules. Never commit it.
Use `docker compose config --quiet` without rendering credentials. Fresh gateway
and relay state is authorized for this recovery; keep `data/telegram-approvals`
UID/GID 1000 and mode 0700. Retain old Matrix relay state untouched for review.

`telegram-approvals` posts every argument and session context before approval;
oversize actions get no approval controls. Only an allowed human in the home DM
can use a button bound to that prompt, or reply to it with `!approve <ID>` or
`!reject <ID>`. Edits, unknown users, groups, bots, stale commands and reused
prompts are rejected. Decisions/cursors and execution attempts are persisted before
acknowledgment/dispatch. The gateway still consumes the exact stored action once.

Telegram sends have no client transaction-ID deduplication. Each message/document
has a durable send claim; interrupted or ambiguous sends become `uncertain` and
are **not automatically resent**. Only explicit Telegram 429 rejections get up to
three attempts with bounded delay. Planning output is fetched only through the
gateway's sanitized workflow route, frozen in private relay state and sent as
complete Markdown documents. Incomplete attachments retain a failure and bounded
text fallback; no planning run is replayed to repair delivery. Review uncertain
claims with the relay stopped and its state backed up. Do not delete claims or
restore stale state to force retries. Configuration changes to relay bot/home
identity are rejected when retained state belongs to another identity. Run only
one relay instance; no multi-host coordination is claimed.

For cutover, validate current-image native tool registration/authorization before
starting adapters (a new `stable` tag is not the old accepted image). Check work is
idle, then stop the old `matrix-approvals` service using its previous Compose
configuration if it exists; do not use broad `--remove-orphans`. Build/recreate
only gateway, Hermes and the new relay as needed. Broker policy content is unchanged.
Verify health, native registration, Telegram conversation, authorized approval and
rejection, unknown-user/group rejection, scheduled delivery and sanitized plan
attachments. Unit tests do not prove these live flows. No real restart/paid planning
request is required just to validate transport; use an explicitly authorized action.
Rollback requires the previous Compose/config plus retained native/relay state;
never have two processes polling one bot or two relays executing the same approval.
Telegram evidence fields are additive; historical Matrix decisions and gateway
approval/run/audit records remain readable. Telegram state uses its own version-1
file and does not import Matrix decisions or delivery claims.

References: [Telegram Bot API](https://core.telegram.org/bots/api),
[Hermes Telegram home channel](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/telegram).
Installed-image verification remains necessary for the version-dependent native guard.

## Historical Telegram alongside Matrix (TG-02)


TG-02 prepared this configuration; [TG-04 deployed it alongside Matrix](../../reports/2026-11-25-hermes-telegram-tg04.md)
on 2026-11-25 after operator approval. Full live acceptance remains pending.
The native adapter and exact keys were checked against the installed image ID
`sha256:2f305c9bdc81731f48664586d23cb6a6f838a15ad7be1bfabe0c3c269d8e09b9`.
`plugins/platforms/telegram/gateway_env.py` maps `TELEGRAM_BOT_TOKEN` to adapter
enablement; `adapter.py` selects polling when `TELEGRAM_WEBHOOK_URL` is empty.
No inbound port or webhook secret is needed. Keep the current image pinned;
this task does not authorize an upgrade.

Put `TELEGRAM_BOT_TOKEN` and a nonempty `TELEGRAM_ALLOWED_USERS` in the existing
private `apps/hermes/.env` through the normal secret-handling workflow. The user
list must contain only comma-separated positive numeric Telegram **user** IDs;
no usernames, wildcards, negative group IDs or whitespace-only entries. Do not
paste tokens into chat, Trello, Git or command arguments. Compose rejects missing
or empty values; the read-only runtime guard rejects malformed lists before
native startup (positive ASCII decimal IDs, up to sixteen digits, comma-separated;
surrounding spaces are trimmed). Keep the bot separate from
notification bots and preserve all existing Matrix credentials and settings.

The installed runtime uses `telegram.unauthorized_dm_behavior: ignore` to avoid
minting pairing requests for unknown DMs. `telegram.group_allow_from: []` is an
explicit empty sender set at native message intake, including groups, forums and
channel posts. An empty group-chat allowlist by itself would not deny a platform-
allowlisted user's group messages. Guest mode, group observation, bot access,
global user grants and both open-access flags are explicitly disabled in Compose.
No Telegram home channel is introduced, so schedules and approvals stay on Matrix.

Native slash commands have a separate permission path from model tools. The
nonempty `allow_admin_from: ["-1"]` activates native slash gating with an ID that
cannot be a positive Telegram user ID; **an empty admin list disables gating in
this image**. Only `help`, `whoami`, `new`, `reset`, `stop`, `status`, `usage`,
`context`, `title` and the restricted `model` command are allowed.
`usage`, `context` and `title` expose usage/context diagnostics
and let the user name the current session; they do not grant command administration.
Group command administration is similarly gated. This preserves native skill reads
through the model while excluding command-based configuration, update, toolset
changes and cron management.

### Optional DeepSeek provider and session switching

The initial model remains `zai` / `glm-5.3`. Set `DEEPSEEK_API_KEY` privately in
`apps/hermes/.env` to enable the additional native DeepSeek provider. Compose
passes this optional key only to Hermes and pins its API endpoint to
`https://api.deepseek.com/v1`; no custom provider or state migration is needed.
An empty key leaves GLM usable and a DeepSeek selection returns a configuration
notice without changing the current model.

The Telegram runtime guard permits these exact choices:

| Command | Session route |
| --- | --- |
| `/model glm` | `zai` / `glm-5.3` |
| `/model deepseek` | `deepseek` / `deepseek-v4-flash` |
| `/model deepseek-pro` | `deepseek` / `deepseek-v4-pro` |

DeepSeek currently serves the legacy `deepseek-v4-flash` model ID through its
current Flash model; see the [provider's model reference](https://api-docs.deepseek.com/quick_start/pricing/).
The legacy ID remains in the switcher to match the installed Hermes catalog.
Bare `/model` shows the choices. Extra arguments, global/runtime/reasoning flags,
arbitrary models and native picker callbacks are rejected. Accepted choices are
rewritten to explicit native `--provider` and `--session` arguments. The commit
guard separately rejects global, one-turn and reasoning changes or picker
callbacks. This is an enforced command adapter, not a model instruction.

Only the current chat's native model override changes; the default config,
other chats, tool inventory, approval policy and retained native state formats
are unchanged. Session overrides use the existing Hermes persistence mechanism.
Existing sessions with overrides retain them until switched; selecting `glm`
sets that chat's route back to GLM. The read-only config mount remains in place.

This guard depends on the installed native model handler API and fails startup
if its signature changes. Before rollout, run the Telegram policy/config/model
unit checks and the offline installed-image verifier; `--evidence /tmp/<file>.json`
can select a writable evidence destination without altering existing report
ownership. These tests use fixture credentials and do not call a model.
After filling the key, recreate only Hermes following the rollout procedure;
loading `.env` or changing Compose does not update the existing process's
environment. Native registration and a user-controlled switch are separate
acceptance checks; no paid DeepSeek call is part of offline verification.

Before deployment, recheck both `data/hermes/pairing` and
`data/hermes/platforms/pairing` for `telegram-approved.json` and
`telegram-pending.json`, plus native `.env`, legacy `gateway.json` and secondary
profiles for alternate Telegram/global grants. Native Hermes treats existing
approved pairing records as additional grants. This deployment's runtime guard
overrides that behavior for Telegram: only Compose's validated startup user list
can authorize a human in their own DM, including callbacks and platform events.
It forces unauthorized Telegram DMs to ignore mode. Pairing/global/role/chat
grants cannot broaden this policy; retained records are preserved without edits.
If records or unexpected grants exist, stop rollout and review them with the
operator; do not delete or migrate native state automatically. No native pairing
approval is part of this setup. Repeat the check immediately before rollout.

The 2026-11-25 read-only inspection found zero Telegram approved/pending records
in both layouts, no Telegram/global authorization keys in the native `.env`, no
legacy `gateway.json`, no secondary profiles and no Telegram token in the running
process. The operator confirmed BotFather group joining disabled, inline mode
disabled, group privacy enabled and owning-account two-step verification enabled.
These are dated observations and operator attestations, not live Telegram API
acceptance. See the [TG-02 verification report](../../reports/2026-11-25-hermes-telegram-tg02.md).

The [TG-03 security review](../../reports/2026-11-25-hermes-telegram-tg03.md)
reproduced wildcard and group-callback gaps. The
[TG-03 fixes](../../reports/2026-11-25-hermes-telegram-tg03-fixes.md) add a read-only
`runtime_guard` mount selected by a pinned `PYTHONPATH`. Python's `sitecustomize`
installs a Telegram-only guard on native `GatewayAuthorizationMixin` before CLI
or supervised gateway startup. It freezes the validated Compose user IDs before
native dotenv/profile loading and rejects groups, unknown users, mismatched DM
chat IDs and bots, including retained-prompt callbacks. Initialization failure
stops the interpreter with a sanitized error. Other platforms retain native
authorization. This integration depends on the installed native method interface;
re-run installed-image tests before any image change. Keep the guard mounted for
every Telegram-enabled gateway process; trusted host/container administrators
can bypass it by changing the launcher/environment or running Python with `-S`.

Validate locally from the repository root:

```bash
python3 -m unittest discover -s scripts -p 'test_hermes_telegram*.py'
python3 -m unittest discover -s scripts -p 'test_verify_hermes_skills.py'
python3 scripts/verify_hermes_skills.py
```

The last command uses a disposable container with no network, fixture credentials,
an isolated home and read-only proposed config/plugin/bridge mounts. It checks
CLI/Matrix/Telegram/cron effective schemas and seventeen native Telegram cases without
starting an adapter or making model/Telegram requests. Private detailed evidence
is written to ignored `reports/hermes-skills-static-evidence.json`. The installed
image's cached Python bytecode failed with `bad marshal data`. Production now
sets `PYTHONPYCACHEPREFIX=/tmp/hermes-pycache` on a private 128 MiB tmpfs, owned
by the image's UID/GID 10000 and recreated when the container starts. The MCP
configuration explicitly forwards that path through native environment filtering.
The harness uses this same configuration, with no bridge bytecode override, and
checks native CLI/gateway imports plus real MCP registration. The image and
retained native home are unchanged. This verifies the import/cache boundary;
full service startup and live Matrix/Telegram acceptance belong to TG-04.

For TG-04, after TG-03 review and explicit deployment approval:

1. Record the accepted image ID and pre-TG-02 Git revision. Preserve the current
   private environment and native state. Check active conversations, cron work,
   pending approvals, relay delivery claims and planning runs; let work finish or
   record a recovery plan before interrupting Hermes.
2. Verify numeric IDs, pairing/alternate grants and BotFather/account settings;
   inject credentials privately. From `apps/hermes`, run
   `docker compose config --quiet` without printing expanded secrets.
3. Recreate **only** Hermes with
   `docker compose up -d --no-deps --force-recreate hermes`. No pull/build/upgrade,
   gateway, broker or approval-relay restart is required.
4. Check native registration, authorized/unauthorized Telegram DMs and group
   rejection, safe slash commands, Matrix conversation and Matrix approval
   routing in fresh operator-controlled sessions. A live model call or approval
   event needs its own authorized acceptance scope. Do not test a real restart
   tool or paid workflow merely to check chat. Review bounded private logs for
   credential leakage; polling readiness does not prove application acceptance.

For rollback, after approval to interrupt Hermes, remove the Telegram credential
and authorization forwarding from Compose and the Telegram platform selection/
configuration added in TG-02, restoring Matrix-only conversation. Retain the
verified `PYTHONPYCACHEPREFIX` environment/tmpfs and MCP cache forwarding to avoid
reintroducing the damaged-image-bytecode failure. Validate Compose, then recreate
only Hermes using the **same existing image**. Keep
`data/hermes` and all current gateway/relay/FlowForge state and claims; do not
restore stale snapshots or reset sessions. The restored Compose stops forwarding
the Telegram credential; retain or remove its private `.env` entries according to
operator secret policy. Verify Matrix conversation, registration and approval
routing. Never use `down -v` or start a second poller with the same bot token.

Compatibility: the native Hermes gateway consumes the new env/config keys; only
Telegram's selection is added. Matrix/CLI/cron toolsets, the MCP bridge's fifteen
schemas, gateway/broker contracts, relay credentials and persisted approval/run/
delivery formats are unchanged. Runtime authorization is narrowed for Telegram
only; native pairing grants remain stored but cannot expand its startup allowlist.
The disposable cache adds no persisted-state format. Native Telegram sessions and update receipts,
once deployed, stay in the existing Hermes home and are retained on rollback;
the old Matrix configuration leaves them unused. There is no state migration.

## Pentagon Gateway rename

The Hermes tool gateway is **Pentagon Gateway** (`pentagon-gateway`). FlowForge
remains the separate task runner and planning API (`flowforge-api`); its
`FLOWFORGE_*` settings, `/flowforge/*` routes and `flowforge_*` MCP tools are unchanged.
The gateway source/package, Compose service, internal DNS name and private state
path are now `apps/pentagon-gateway`, `pentagon-gateway`,
`http://pentagon-gateway:8080` and `data/pentagon-gateway` respectively.

For an existing deployment with the old `flowforge-gateway` service, perform one
coordinated cutover from `apps/hermes` after checking active Hermes conversations,
cron work, pending approvals, relay deliveries and planning runs. Let active work
finish first. Build and validate before interruption:

```bash
docker compose config --quiet
docker compose build pentagon-gateway matrix-approvals
```

Stop the callers and broker, then the old gateway. Move the existing private state
directory on the same filesystem, preserving all approval claims, audit records,
caches, ownership and permissions. The destination must not exist. Do not create
an empty replacement or overwrite records with an older snapshot.

```bash
docker compose stop hermes matrix-approvals homelab-broker
docker stop personal-agent-flowforge-gateway-1
test -d ../../data/flowforge-gateway && test ! -e ../../data/pentagon-gateway && mv ../../data/flowforge-gateway ../../data/pentagon-gateway
docker compose up -d --no-deps --wait pentagon-gateway homelab-broker
docker compose up -d --no-deps --force-recreate hermes matrix-approvals
```

The container name above belongs to the existing `personal-agent` Compose project.
Verify gateway health, native tool registration, MCP discovery/read-only inspection
and retained state before removing the stopped old gateway:

```bash
docker compose exec -T hermes python - < ../../scripts/verify_hermes_tool_registration.py
docker compose exec -T hermes python - < ../../scripts/verify_hermes_mcp.py
docker compose ps
docker rm personal-agent-flowforge-gateway-1
```

The broker reloads its relocated policy mount; the relay and Hermes reload the new
gateway URL. The planning API and production task runner are unaffected.
Credentials, policy contents, HTTP/MCP contracts, native Hermes state and persisted
record formats are unchanged. Historical deployment reports retain service names
used at the time. Refresh/check the homelab knowledge projection after updating
documentation, using the commands below.

For rollback, stop the new callers/broker/gateway, move the **current** state back
to `data/flowforge-gateway`, restore the previous source paths and Compose/bridge
configuration, and start the previous services. Preserve any records written since
cutover; never restore stale approvals or delivery claims. Do not run both gateway
instances against the same state directory.


## Curated native skills

The installed image was inspected on 2026-10-22: **Hermes v0.22.3 (2026.9.24),
upstream `5b147ab0`**, image ID
`sha256:2f305c9bdc81731f48664586d23cb6a6f838a15ad7be1bfabe0c3c269d8e09b9`.
The source inside that image, rather than a newer upstream configuration example,
defines this integration:

| Installed source | Behavior used here |
| --- | --- |
| `agent/skill_utils.py:get_external_skills_dirs/get_skill_search_roots` | Reads `skills.external_dirs`; trusted project, local, create-dir, then external precedence; name collisions can shadow an external skill |
| `tools/skills_tool.py:skills_list/skill_view/check_skills_requirements` | Native metadata discovery and full loading; read tools are always available, with no terminal/file/browser/delegation requirement |
| `agent/system_prompt.py:_skills_prompt`, `agent/prompt_builder.py:build_skills_system_prompt` | Native name/description index is presented when skill tools are offered; the model selects a skill with `skill_view` (or a user explicitly preloads it) |
| `toolsets.py`, `model_tools.py`, `hermes_cli/tools_config.py` | Platform selection resolves groups, subtracts disabled groups, then filters actual tool schemas by availability |
| `agent/oneshot_footprint.py` | Finite CLI queries hide `skill_manage`; interactive Matrix sessions do not, so a CLI-only check would miss it |
| `agent/skill_preprocessing.py`, `pm/install.py` | Inline shell is optional and off; loading a skill with `deps` can otherwise attempt lazy installation |

`skills/homelab-service-diagnosis/SKILL.md` is the single curated skill. Compose
mounts `./skills` at `/opt/hermes-curated-skills:ro`; `skills.external_dirs` adds
it to native discovery. It does **not** replace `/opt/data/skills` or change the
existing writable `/opt/data` memory/state mount. The skill has no scripts,
package dependencies, secret requirements or execution requirements.

The installed `skills` group also includes **`skill_manage`**, an authoring tool
unneeded for this task. This version has no config-only per-native-tool filter.
The small, read-only mounted `plugins/homelab-skill-tools` defines
`homelab-skills-read` through the installed `toolsets.create_custom_toolset` API,
containing exactly `skills_list` and `skill_view`. It adds no handlers, tool
overrides, shell hooks or model execution capability. This helper uses a
version-specific core import rather than a stable `PluginContext` method;
revalidate it against the installed source on upgrades. If it fails to load,
the custom group does not resolve; do not fall back to enabling all skills.

CLI, Matrix and cron select that narrow group. Existing memory/scheduling/MCP
selections remain. `skills.inline_shell:false` prevents shell expansion during
loads, `security.allow_lazy_installs:false` prevents automatic acquisition of
skill dependencies, and `curator.enabled:false` prevents background skill
maintenance. Neither terminal, general files, code execution, browser nor
delegation is enabled. Native reads can update Hermes' own skill usage/cache
metadata under writable state; this does not grant the model file-writing tools.
The existing MCP write tools remain available for separately requested actions;
the skill and SOUL explicitly prohibit invoking them or creating approval
requests during diagnosis. This is a procedural boundary, not a new gateway
permission class or a hard per-request removal of write tools.

The procedure discovers configured coverage when a target identifier is unknown
or coverage is needed, clarifies genuinely ambiguous services, inspects state,
reads a bounded log tail when useful, and searches `project="homelab"`. Discovery
cannot choose a target on the user's behalf; restart levels do not grant approval.
Its English reply leads with
a short plain-language assessment, distinguishes observed facts from documented
guidance and labelled hypotheses, and explains the useful next step and material
verification limits. Routine replies use readable source labels; exact file/line
references and technical details are supplied when useful or requested. Native
tool results retain the full evidence and original documentation references.

Installed `gateway/display_config.py` and `gateway/run_turn.py` support the
Matrix-specific `display.platforms.matrix` settings used here: `tool_progress: log`
keeps tool-progress messages out of chat and writes them to the native rotating,
redacted `logs/tool_calls.log` under the Hermes home (5 MiB × 3). Native session
tool results and gateway audit remain available. `interim_assistant_messages: false`
hides intermediate schema/skill commentary; `show_reasoning: false` keeps reasoning
hidden. These are presentation settings, with no additional tool permissions.
The gateway resolves display settings for each turn. A continuing conversation
can still reuse its saved system prompt and previously loaded skill content;
verify revised writing instructions in a fresh user-controlled session. In
Matrix, send standalone `!new` without a mention/display-name prefix, choose
**Approve Once** if prompted, and wait for the reset confirmation before testing.
Keep the confirmation guard enabled. The operator must not send these events
on the user's behalf. Refresh the homelab knowledge snapshot after publishing
changes to its allowlisted documentation, using the refresh procedure below.

Matrix reply instructions in `SOUL.md` favor short paragraphs, simple bullets,
selective bold labels and readable citations. They discourage wide tables, raw
JSON and repeated status messages while retaining material caveats and exact
approval details. This is model guidance; it does not force formatting or alter
the native Matrix adapter. Auto-threading and mention settings remain as defined
in Compose. The compact presentation change is locally tested, not live accepted.

### Skills validation and rollout

The 2026-11-06 temperature request took 477.8 seconds; four completed GLM
calls accounted for about 462.5 seconds while diagnostic tools completed in
under a second each. This profile has no host sensor/metrics tool. SOUL and
the curated diagnosis skill now require an immediate capability-limit reply
for live host metrics, without searching for disabled shell tools or treating
documentation/container inspection as a measurement. This is model guidance,
not an enforced per-request tool filter.

For the small allowlisted catalog, `tools.tool_search.enabled: "off"` presents
the selected schemas directly, removing search/describe model round trips.
The existing tool selection and gateway permissions still apply. The tradeoff
is a larger initial schema payload; re-evaluate if the catalog grows.
Native `providers.zai.request_timeout_seconds` and `stale_timeout_seconds` are
60 seconds. The request timeout is a transport wait limit and the stale setting
applies to non-stream calls; neither is a total streamed-response deadline.
`agent.gateway_timeout_warning: 60` sends one native inactivity warning and
`gateway_timeout: 120` interrupts an inactive turn. Activity resets the watchdog,
so these settings do not guarantee a two-minute total response time. Slow but
active generation can continue. Existing `api_max_retries: 1` means one attempt
in the installed runtime; automatic recovery remains disabled. No failed or
uncertain tool write may be replayed because of a model timeout.

These configuration keys were checked against the installed source. The native
registration verifier also checks that CLI/Matrix/cron offer the full selected
catalog directly and that native provider resolvers load the wait limits.
Consumers are the native agent/provider loader and gateway watchdog; no gateway
API, approval/execution record or native session format changes. Saved session
prompts/loaded skills remain intact and can retain earlier guidance. Rollout
requires reloading Hermes, then a fresh user-controlled session for prompt
acceptance; do not reset sessions or send Matrix test events on the user's behalf.
Local validation does not establish live GLM latency or Matrix timeout delivery.

Run the offline installed-image checks from the repository root:

```bash
python3 scripts/verify_hermes_skills.py
```

This uses the live container's exact image ID with networking **disabled**, fake
gateway credentials, a disposable tmpfs Hermes home and a copy of only the
existing skills. It mounts the proposed configuration/curated skill/helper,
registers all sixteen MCP schemas through Hermes' native subprocess
environment, checks effective CLI/Matrix/cron schemas (including prohibited
tools and absence of `skill_manage`), and verifies the native prompt index,
`skills_list` and `skill_view` resolve the expected mounted skill and exact bytes.
It compares production container IDs/start times and skill/memory file hashes
before/after, then removes the test container. No Matrix adapter is started.

Live behavioral acceptance is a separate, explicitly approved external-data
egress step:

```bash
python3 scripts/verify_hermes_skills.py --live
```

It forwards only the existing GLM/gateway credentials, keeps Matrix credentials
absent, and asks three fresh CLI sessions to diagnose Vaultwarden, clarify an
ambiguous Matrix target, and discover configured coverage without choosing a
target. It retains all existing tool schemas. A validation-only
copy of the MCP bridge blocks any HTTP call other than policy discovery, diagnostic service reads
and `project="homelab"` retrieval before reaching the real gateway; any blocked
attempt fails acceptance. Native `skill_view` selection, inspect/log/search
calls, bounded log requests and absence of write-tool calls are checked from
the isolated session database. The coverage case must call discovery and ask
for a target without inspecting one. Inspect the saved English answer and tool
results manually: ensure the answer is readable without internal tool names,
raw fields or snapshot metadata; state claims match runtime evidence; documented
guidance is attributed clearly and traceable to original `source.reference` and
`source.kind` in the retained tool results; hypotheses are labelled; and
unverified reachability/backup success is not asserted. Source/answer separation
is semantic review, not a keyword-only assertion. Successful native loading by
itself does not prove model selection or answer quality.

Private evidence is stored in Git-ignored
`reports/hermes-skills-static-evidence.json` / `reports/hermes-skills-evidence.json`.
The offline command covers configuration selection for CLI, Matrix and cron;
`--live` covers CLI behavior only. Neither proves end-to-end Matrix behavior.
After approved deployment, repeat an authorized diagnostic request in Matrix
and inspect the native session/tool trace and gateway audit for no writes or
approval creation. Do not use a real restart as a diagnostic test.

Initial installation requires operator deployment to add the mounts and load
the plugin. From `apps/hermes`, after validation/review, recreate only Hermes
when deployment is needed:

```bash
docker compose config --quiet
docker compose up -d --no-deps --force-recreate hermes
docker compose exec -T hermes python - < ../../scripts/verify_hermes_tool_registration.py
```

Recreation adds the two mounts and loads the plugin/configuration/SOUL. The
existing runtime skills and writable memory remain mounted. Do not recreate
the gateway, broker, Matrix services or other applications for the initial skill
installation alone. The discovery API addition also needs the gateway rollout
described under [Service discovery and rollout](#service-discovery-and-rollout) below.
Because this README is in the homelab documentation allowlist, refresh/check
the homelab knowledge projection with the documented host commands when
publishing the updated documentation. Projection refresh needs no restart.

2026-10-22 latest acceptance covers **isolated CLI and real Matrix behavior**.
Native discovery/loading and effective CLI/Matrix/cron permission checks passed.
The configured GLM provider selected the skill and used service inspection,
100-line logs and `project="homelab"` retrieval. An ambiguous Matrix target
produced a question with no personal MCP calls before an actual user choice.
No diagnostic write or approval request was attempted. Manual review and user
feedback accepted the short English Matrix reply; technical progress stayed in
private logs. The final Matrix turn loaded the exact current curated skill.
See [the sanitized deployment and acceptance report](../../reports/2026-10-22-hermes-skills.md)
for evidence, earlier failures, a minor wording limitation and rollout details.

The isolated CLI ambiguous case also stopped when native clarification was
unanswered/undelivered, with no personal MCP calls. Its validation guard and
production isolation remained intact. The initial integration deployment
recreated only Hermes and preserved memory/runtime skills; subsequent writing
and display changes used the existing mounts and required no further restart.

This fixes an earlier live failure in which the model followed the native
one-shot clarification fallback and inspected guessed targets. The skill and
SOUL now require an actual user choice and explicitly stop on failed,
unavailable or unanswered clarification, even if a tool notice suggests making
an assumption. The same failed trace remains rejected by the checker; the
previous evidence/report is retained locally under
`reports/hermes-skills-before-clarification-fix-*`.

The harness was corrected to give its tmpfs home private UID/GID 10000 ownership,
read that home as the same unprivileged observer, retain failed CLI output
privately, and validate underlying calls inside native `tool_call` batches.
Eight regression tests cover direct/deferred calls, nested writes, unanswered
clarification, missing final questions, coverage discovery without target
selection, and the validation HTTP guard. Before the discovery addition, the
latest live command exited successfully with complete native observations and
both final answers in private evidence; no trace recovery was needed. See
`reports/hermes-skills-acceptance.md` locally. This is one observed passing run,
not a guarantee of all future model behavior; deployment and end-to-end Matrix
acceptance remain separate steps.

To change the scheduled-delivery room, edit `MATRIX_HOME_ROOM` and run
`docker compose up -d --no-deps hermes matrix-approvals`. `/sethome` tries to save the
read-only configuration and is not supported in this deployment. The environment setting
uses native Hermes delivery and persists across recreation. Encrypted rooms and voice
transcription require a later Hermes-native provider/encryption setup.

## Matrix approvals

A CONFIRM operation returns `APPROVAL_REQUIRED` with an ID and ten-minute expiry. It does
not execute. The trusted listener posts the gateway's exact tool and arguments as a notice
in the Hermes room, and adds two native reaction controls beneath it:

- Tap **✅ Approve** to approve the exact proposed action.
- Tap **❌ Reject** to reject it.

These are text reaction chips, not Telegram inline keyboards. Their appearance
depends on the Matrix client. Existing pending prompts retain their plain
Approve/Reject or ✅/❌ controls; follow the labels shown on the exact trusted
prompt. Each prompt accepts only the exact labels for its stored control style.

There is no need to copy an ID. The first valid decision takes effect immediately;
removing a reaction does not undo an already accepted action. Bot-seeded controls never
authorize execution themselves. The signed reaction must come from the allowed user and
point to that exact pending, unexpired prompt. Other messages/reactions cannot authorize it.

Text commands remain a fallback:

```text
!approve APPROVAL_UUID
!reject APPROVAL_UUID
```

Tap a reaction or send the chosen command from the authorized personal Matrix account in that room. Plain
“yes”, bot messages, another user/room, edited/redacted messages, old commands and unknown
IDs cannot approve an action. A timeline gap causes commands to be skipped for safety.
The prompt is sent independently from the agent, with a stable Matrix transaction ID;
the listener checks that the room is unencrypted before every send. Oversized proposals
are never truncated into an approval prompt: they require review through the operator API.

The listener records the Matrix sender, room, decision event and prompt event with the
gateway. It then executes the exact stored action once. Gateway approval state is consumed
durably before the effect; a crash or ambiguous outcome is reported for review, never
blindly replayed. Results return through the listener. For planning runs, the listener
polls that specific run and delivers completed plans as described below. It does not run
another planner or schedule business workflows. Existing cron jobs are untouched.

New approvals read as requests: a question about the action, a description of its
effect, the user's original request, and the exact tool and all arguments as
visible labeled details. Known restart, task-planning and dummy actions use fixed
descriptions; other tools explicitly say their effects are not summarized. No model
call generates an approval summary. Nested objects and lists retain every key,
value and scalar type. Strings are quoted; booleans, null and empty containers are
identified explicitly. No action argument is collapsed or truncated.

Expiry is shown in Warsaw time. The exact UTC expiry, full approval ID and fallback
commands are retained in an expandable footer, with all content included in the
plain-text fallback. ✅ Approve/❌ Reject reaction chips remain the main controls.
The relay sends `org.matrix.custom.html` alongside a complete plain-text `body`.
All dynamic values are escaped; proposal text and plan excerpts are never interpreted
as HTML. In addition to the source-size guard, new request payloads exceeding
60,000 UTF-8 bytes require operator review instead of an incomplete prompt.
Result notices lead with status;
restart notices distinguish Docker acknowledgment, observed container state and
the absence of application/reachability verification. Planning completion notices
retain task/run IDs, outcome and available filenames without a success mark for
attachment delivery. File delivery remains a separate tracked operation.

For example, a verified restart result begins:

> **Restart acknowledged by Docker**
>
> Service: vaultwarden
>
> Container is running and Docker reports healthy.
>
> Docker state only; application recovery and external reachability were not checked.

Compatibility: only new relay prompt records receive `presentation: compact-v1`.
New records also receive `controlStyle: text-emoji-v1` before any prompt or control
send. Existing `text-v1` records retain plain Approve/Reject controls.
New prompts use `promptLayout: request-v1`; records without it retain their
original JSON-style presentation, including unconfirmed sends across an upgrade.
Records without `controlStyle`, including earlier compact prompts, retain emoji
controls and their original reaction payloads/transaction IDs. Unknown styles
cannot authorize a reaction; explicit text commands remain available.
Their additive `messages` map freezes each complete Matrix notice payload before
dispatch, including HTML, so ambiguous sends retry the same transaction/content
after restart. New compact workflow snapshots also retain `notice.formatted_body`.
Existing prompt records without the presentation marker retain legacy plain-text
messages and stored workflow bodies. The consumers affected are the relay/state
reader and Matrix clients; MCP, gateway, broker and adapter contracts are unchanged.
An older relay can read these additive records but does not honor frozen compact
payloads or text control styles: let pending approvals/notices/deliveries finish
before rolling back to that version. Otherwise text chips may stop responding and
unacknowledged control sends may change payload under an existing transaction ID.
Never remove execution claims or media progress to make a rollback retry work.

Rollout requires only the `matrix-approvals` image and a Hermes reload for `SOUL.md`,
after checking active work as described in the engineering rollout guide. No live
Matrix send, session reset, service restart or paid call is part of local validation.
The request-layout change touches only the relay and needs no Hermes recreation.

### Planning result delivery

A completed run produces one deterministic English notice with its task ID, run ID,
outcome and available plan filenames, followed by `concept-plan.md` and
`grounded-plan.md` as complete UTF-8 Markdown `m.file` attachments. There is no model
summary or inferred conclusion. Failed runs produce only a short notice with the
task/run IDs and error code, without dumping outputs or tracebacks.

The only source is the authenticated gateway's GET `/approvals/:id/workflow`
response, after gateway redaction. The relay never reads raw FlowForge files and
needs no source/output mount. It uploads these sanitized bytes through Matrix's
media API using the existing `MATRIX_ACCESS_TOKEN`, then sends the file events to
`MATRIX_HOME_ROOM`. The room must remain unencrypted; uploads and sends check this.

Delivery progress lives in `data/matrix-approvals/matrix-approvals.json` under each
prompt's `workflowDelivery`: the frozen sanitized plans, notice/fallback bodies,
per-file upload status, Matrix media URI and acknowledged event IDs. Keep this
state volume and the existing Matrix account/token across restarts. Message retries
reuse the same transaction ID and content, following [Matrix transaction semantics](https://spec.matrix.org/v1.17/client-server-api/#transaction-identifiers).
An acknowledged upload is reused. POST media uploads have no transaction ID, so
the relay durably claims each attempt before sending. A timeout, server error,
invalid success response or crash before saving the media URI leaves the upload
`uncertain`; it is never automatically repeated. Explicit HTTP upload rejections
are recorded as failures. Rate-limit rejections alone retry automatically, at most
three attempts, respecting retry timing with a minimum 30-second delay.

If any attachment remains undelivered or a required plan is missing, delivery stays
`failed` and the listener sends one bounded fallback: at most 3,000 UTF-8 bytes per
undelivered plan, with explicit truncation markers. Complete available sanitized
plans remain in relay state. Failed deliveries are excluded from normal completed
prompt pruning. Confirmed files are not resent; unconfirmed message sends keep
retrying the same transaction, including after a restart. A fallback send failure
is also durable and retried; it never marks attachment delivery successful.

For operator recovery, stop the relay and back up its state before inspecting or
editing delivery records. For `uncertain` uploads, first determine whether Matrix
accepted the upload and recover its URI if possible; do not clear claims blindly.
If recovery cannot establish the outcome, retain the failure record and review the
full sanitized text in relay state. Do not attach raw files from `data/flowforge-api`.
Approval decisions and execution claims must remain intact; never resubmit the paid
planning run to repair delivery.

To deploy only this relay change using the existing environment and state volume:

```bash
cd apps/hermes
docker compose config --quiet
docker compose build matrix-approvals
docker compose up -d --no-deps --wait --wait-timeout 60 matrix-approvals
docker compose ps matrix-approvals
docker compose logs --tail 50 matrix-approvals
```

No gateway, planner or broker rollout is required. Validate with the local gateway
test suite first; deploying the relay resumes tracked result deliveries without
re-executing their runs. The attachment delivery change was deployed on 2026-10-23
from implementation commit `11ef38a`; see [deployment and verification](../../reports/2026-10-23-flowforge-matrix-delivery.md).
No paid workflow or live Matrix attachment send was used for rollout validation.

The agent cannot grant approval and should not resubmit or retry a pending write. Approval
commands belong to the listener; Hermes should leave their execution to it. A plain chat
reply claiming to be the user is not evidence of approval.

Operator CLI fallback remains available:

```bash
docker compose exec pentagon-gateway node /integration/operator.mjs
docker compose exec -e OPERATOR=your-name pentagon-gateway node /integration/operator.mjs APPROVAL_UUID approve
```

The fallback marks approval only; Matrix-approved requests are executed automatically by
the listener. Run one gateway and one listener replica; file state is not a distributed lock.

## Restart verification and rollout

An approved service restart consumes the same exact-action approval durably before
execution. The broker sends **one** Docker `POST /containers/:name/restart?t=10`.
Only after Docker acknowledges that request does it poll read-only container inspect.
Verification never sends another restart, including when inspection fails or times out.
The listener reports the outcome in concise English in the original Matrix room.

The Docker request has an absolute 15-second deadline, including response headers and
body. Verification then has a separate 10-second window, with inspect requests capped at
2 seconds or the remaining window, whichever is smaller, and 500 ms between starting
observations. The maximum nested operation budget is 25 seconds, leaving headroom inside
the gateway's 30-second broker request, the relay/MCP's 35-second requests and Hermes'
40-second tool budget. Synchronous execution therefore fits; no asynchronous execution
endpoint or extra execution retry is introduced. Slow health checks can outlast this window.

Example gateway result (also persisted in the approval's `outcome`):

```json
{"success":true,"data":{"service":"example-service","restarted":true,"restart":{"status":"acknowledged"},"verification":{"source":"docker","windowMs":10000,"elapsedMs":500,"attempts":2,"status":"healthy","observation":{"status":"running","running":true,"health":"healthy"}}}}
```

`verification.status` distinguishes:

| Status | Observed result |
| --- | --- |
| `healthy` | Container is running and Docker reports healthy. |
| `running_no_healthcheck` | Container is running with no configured health check (including explicitly disabled checks). |
| `unhealthy` | Container is running but Docker reports unhealthy. |
| `stopped` | Container is stopped or not in the running state, including paused containers. |
| `starting_timeout` | Docker still reported starting when the verification deadline expired. |
| `unavailable` | Inspect failed, timed out, returned invalid state, or arrived after the deadline. |
| `not_attempted` | The restart was not acknowledged, so verification was not attempted. |

Only a starting state is polled again. Healthy, missing-check, unhealthy and stopped
observations end verification immediately. An inspection error ends it as unavailable;
it does not reuse an older starting observation to claim a current state. The response
includes only selected state fields, never health-check output, environment or commands.

`success:true`, `restarted:true` and approval `DONE` mean Docker acknowledged the restart;
always read `verification.status` separately. They do not mean the application recovered
or is externally reachable. No network or application probe is performed here.

If Docker's acknowledgment or the broker response is lost, the gateway returns
`success:false`, `error:"RESTART_UNCERTAIN"`, `restarted:null`,
`restart.status:"uncertain"` and `verification.status:"not_attempted"`. The consumed
approval is stored as `UNCERTAIN`. A timeout is not evidence that Docker did nothing.
Neither gateway nor relay retries execution. A process crash can leave `CONSUMED`;
the existing relay also reports that as uncertain and never replays it. Inspect safely
before deciding on a separate, explicitly authorized action.

This change is tested with fake Docker, broker and Matrix backends only. Deployment is
a separate operator action; no service restart or rollout is part of these tests. Run
the gateway test suite with Node 24+ first. Before a later rollout, let in-flight approved
requests finish and preserve both gateway and relay state directories. From `apps/hermes`:

```bash
docker compose build homelab-broker pentagon-gateway matrix-approvals
docker compose up -d --no-deps homelab-broker pentagon-gateway matrix-approvals
docker compose ps homelab-broker pentagon-gateway matrix-approvals
```

Keep one gateway and one relay replica. Check their health and logs without submitting
a restart request. Do not replay consumed or uncertain approvals to validate a rollout.

## Stable tool API

Except `/health`, endpoints require the gateway bearer credential. Tool calls also require
percent-encoded `X-Session-Id` (max 200 characters) and `X-User-Request` (max 2000). These
are agent-supplied audit annotations, not authenticated Matrix identity. Approval decisions
use verified Matrix event metadata from the separate trusted listener.

| Method/path | Input | Permission |
| --- | --- | --- |
| GET `/approval-status/:id` | — | READ; known approval in original session |
| GET `/health` | — | unauthenticated process liveness |
| POST `/knowledge/search` | `{query,project?,scope?,limit?}` | READ |
| GET `/flowforge/workflows` | — | READ |
| GET `/flowforge/tasks` | — | READ |
| POST `/flowforge/run` | `{workflow,input}` | workflow policy; task-analysis is CONFIRM |
| GET `/flowforge/runs/:id` | — | READ |
| GET `/flowforge/projects` | — | READ; registered projects filtered by allowlists |
| GET `/flowforge/projects/:project` | — | READ; configuration and effective steps |
| GET `/flowforge/projects/:project/catalog` | — | READ; host workflows and agent metadata |
| GET `/flowforge/projects/:project/status` | — | READ; production queue records |
| GET `/flowforge/projects/:project/doctor` | — | READ; inspection-container preflight |
| GET `/flowforge/projects/:project/sync-preview` | — | READ; directory-source dry run only |
| GET `/homelab/services` | — | READ; configured tool coverage from policy |
| GET `/homelab/services/:name` | — | READ |
| GET `/homelab/services/:name/logs` | `lines=1..500`, optional ISO `since` | READ |
| POST `/homelab/services/:name/restart` | `{}` | service policy |
| GET `/metrics` | — | authenticated metrics |

Hermes can read a known request through `approval_get_status(approval_id, session_id,
user_request)`, backed by GET `/approval-status/:id` with the gateway credential.
Use the original request's session annotation; a different session or missing ID
returns `APPROVAL_NOT_FOUND`. Session annotations are model-supplied, not authenticated
identity. The response includes `approvalId`, `tool`, `status`, `storedStatus`,
`expiresAt`, optional `approved` and the gateway-redacted stored `outcome`. It omits
arguments, conversation context, operator identity and relay event metadata.
Expired PENDING/APPROVED records report `status:EXPIRED` without rewriting storage;
terminal states retain their recorded meaning. CONSUMED can reflect an interrupted
execution and must not be replayed. DONE for FlowForge means submission; use
`outcome.data.run_id` with `flowforge_get_run` for planning progress.

This read does not grant approval, consume a claim, execute, or report Telegram
delivery. The separate bot does not wake Hermes or inject its messages into the
conversation: Hermes checks on user follow-up, without tight polling or a duplicate
write. Gateway audit entries still record these reads.

Compatibility: the MCP catalog/include list adds a sixteenth tool; the gateway
adds this read route. Existing relay, broker, adapter, operator APIs and retained
approval/audit/run/relay/native-session records are unchanged, with no migration.
Deploy the gateway before reloading Hermes' bridge/config/SOUL; an older gateway
returns NOT_FOUND for this new route. Rollback retains all decisions and claims.
Gateway build/recreation and a Hermes reload are required for activation; no relay
or broker restart is required. Local checks do not establish live acceptance.

Approval administration uses the separate approver credential: GET `/approvals`, GET
`/approvals/:id`, POST `/approvals/:id` with decision/operator and optional verified Matrix
metadata, POST `/approvals/:id/execute` for the exact stored approved action, and GET
`/approvals/:id/workflow` for that action's associated planning run. None is a model tool.

All supported service restarts require confirmation except Homepage, which is DENY. An
operator may explicitly designate a low-risk service AUTO_SAFE after local review.
Task-analysis input requires `project:"mentory"`, a discovered `task_id`, its exact
`task_sha256` and optional concise knowledge context. Run discovery before proposing it.
No arbitrary workflow, shell, Docker exec or host file mutation is exposed.

Success is `{success:true,data:...}`; failures use `{success:false,error:"CODE",message?:...}`.
Approval-required is a tool-level failure with HTTP 200. Other errors use 4xx/5xx. Inputs
are limited to 64 KiB; upstream results to 128 KiB; normal upstream calls to 30 seconds.
Long planning jobs acknowledge promptly and expose status. No automatic write retries.

### FlowForge task-analysis: isolated planning and approvals

For FlowForge (flow-forge) planning questions, retrieve this operational guidance
with `knowledge_search(project="homelab")`. Use `project="mentory"` for completed
Mentory history and `project="default"` for coding guidance; neither replaces live
task discovery. The current Hermes tool workflow is `task-analysis` for Mentory.
It runs exactly `concept` then `grounded`, producing `concept-plan.md` and
`grounded-plan.md`. It does not execute the implementation step, edit Mentory's
source repository, change the production task queue or start its scheduled runner.

1. Discover workflows with `flowforge_list_workflows` and tasks with
   `flowforge_list_tasks` before proposing planning. Use the returned task ID and
   exact `task_sha256`. Task discovery applies the current-month gate to automatic
   todo selection and separately lists upcoming tasks and recent completions.
   An empty eligible list is not an empty production queue. Future tasks need an
   explicit user choice; never choose or invent another ID/hash on the user's behalf.
2. For a user-requested analysis, request `flowforge_run` with
   `workflow="task-analysis"` and `input={project:"mentory",task_id,task_sha256}`.
   Optional `input.context` is at most 5,000 characters of concise retrieved
   references with their original citations. Do not use `knowledge_context`.
3. Preserve the conversation's stable `session_id` and original `user_request`.
   The submission requires exact-action Matrix approval. On `APPROVAL_REQUIRED`,
   stop and leave execution to the trusted listener; plain chat assent is not
   approval. Never submit a duplicate while approval or execution is pending.
4. Once a run ID exists, inspect that same run with `flowforge_get_run` when
   needed. Avoid tight polling loops; the listener already polls and delivers
   the result to the approval room. Submission or `RUNNING` is not completion.

### FlowForge central agents and 15-minute timeouts

Each accepted planning request copies the tracked source and selected task into
its own read-only source snapshot, private queue and writable plan-output directory.
The adapter reads `concept-plan` and `grounded-hard` from FlowForge's central agent
library (`FLOWFORGE_AGENT_LIBRARY_PATH`), rather than Mentory's project copies.
Existing step-specific model overrides are preserved. There is one planning run
at a time, no waiting queue, and a 900-second (15-minute) timeout for each step.

Permissions allow the designated plans, source reading/search and the configured
Knowledge Router command. Project plugins and execution agents are excluded.
Serena MCP is disabled in this isolated adapter; grounding uses ordinary code
reading/search. Host Mentory's separate Serena configuration is unaffected.
These are documented adapter boundaries, not a general sandbox guarantee.

The adapter update was deployed on 2026-10-26. Gateway task listing and a native
OpenCode preflight verified allowed task reads/designated plan writes and denied
outside reads, undesignated writes and arbitrary shell. This used no model call
and left the production queue unchanged. Those checks do not establish a new paid
planning run or live Matrix attachment delivery on this version.

### FlowForge host CLI and production task execution

The standalone host installation additionally supports registered projects,
shared workflows, central agents, task-directory synchronization and full task
execution. Its default workflow is `concept` → `grounded` → `execution`.
The registered Mentory project uses the existing JSONL queue; `--sync` is for
directory-source projects, not that registration. Opening the TUI or calling
`flowforge doctor --project mentory --json` and
`flowforge status --project mentory --json` does not run a task.

Hermes can run one exact Mentory task through the production runner using the
`task-execution` workflow and Telegram approval. This includes the execution step,
repository edits, real queue updates and checkpoint resume. `task-analysis` stays
planning-only. Resolve the exact task ID/hash before requesting execution; never
substitute execution for analysis or retry an uncertain write. Existing headless
schedules remain independent. See [approved production execution](../flowforge/README.md#approved-production-execution).

### FlowForge project inspection

For questions about FlowForge's available projects, agents, workflows or queue,
call `flowforge_list_projects`. Resolve an exact project ID; ask the user when
ambiguous. The currently configured read project is `mentory`.

| MCP tool | What it reads |
| --- | --- |
| `flowforge_get_project(project)` | Source mode, configuration limits and effective default steps |
| `flowforge_get_catalog(project)` | Named host workflows, project steps and effective agent IDs/descriptions/models/origins/issues |
| `flowforge_get_project_status(project)` | Queue counts and up to 50 task records, with running/failed records first |
| `flowforge_doctor(project)` | Existing FlowForge preflight over resources mounted in the inspection container |
| `flowforge_preview_sync(project)` | Existing `sync(dry_run=True)` report; full change counts and up to 50 IDs per category |

The host catalog reports capabilities, not gateway permission. Only
`flowforge_list_workflows` lists gateway-authorized execution workflows; it still
lists `task-analysis` and `task-execution`, both requiring confirmation. Agent issues include disabled or unresolved agents;
the existence of an agent or workflow does not establish readiness. Doctor checks
the inspection container, never the host service environment or a model run.

Project status reads production queue records, distinct from `flowforge_get_run`
which reads private planning runs or production execution attempts. `task_total` includes all records; `todo_count`
and `counts` describe queue state, with an explicit `unknown_status_count`.
`truncated` marks the 50-record window. Lock and session observation are explicitly
unavailable: no host lock namespace or private OpenCode session DB is mounted.
Do not infer a live worker or recover stale rows from a `running` record.
Mentory uses JSONL, so sync preview returns `applicable:false` with
`DIRECTORY_SOURCE_REQUIRED`, without changing anything. Directory-mode previews
always return `applied:false`; source changes need a separate operator reset decision.

The separate `flowforge-inspect` service is on the internal upstream network only.
It receives its own API token, no model/Matrix/planning token, Docker socket or
writable volume. Gateway startup rejects reuse of another configured token for
`FLOWFORGE_INSPECT_TOKEN`. Requests select fixed read functions in a 20-second
subprocess; there is no arbitrary CLI, config path, workspace override or write
endpoint. Agent prompt bodies, permissions and notification credentials are
excluded from API results. Metadata/errors are bounded; gateway redaction/audit
still apply. The planning worker's two agent mounts, private queue, approvals and
delivery contract are unchanged. See [inspection mounts](../flowforge/README.md#read-only-project-inspector).

For subsequent authorized rollouts, prepare an independent
inspection token in the private environment; align `FLOWFORGE_READ_PROJECTS` with
gateway `policy.flowforgeReadProjects`. Missing policy fields deny project reads.
Review the mounts/defaults described in the adapter guide, then validate Compose,
build/start only `flowforge-inspect`, rebuild/recreate `pentagon-gateway` and
`homelab-broker` (both read the shared strict policy), and reload Hermes for its
bridge/configuration/SOUL. Leave planning workers, relay and production
FlowForge timers untouched. Run native registration and all six read-only calls;
verify catalog permissions, queue counts and JSONL preview behavior without a paid
run or Matrix event. Refresh/check the existing homelab knowledge projection after
authorization; editing this README alone does not update the deployed snapshot.

Compatibility: six MCP schemas/routes and optional `flowforgeReadProjects` policy
are additive. Existing planning APIs and retained adapter runs, gateway approvals/
audit, relay delivery records and Hermes native state keep their formats. Rollback
must remove the six MCP include entries and new policy field before loading the
old strict gateway/broker policy readers; preserve all current state. An older gateway can
otherwise still perform the original planning workflow.

The inspection extension was deployed on 2026-10-26 after user authorization.
`flowforge-inspect` was added; gateway, broker and Hermes were recreated. Native
registration verified all 15 personal tools for CLI/Matrix/cron, and read-only MCP
smoke verified all six new operations and the existing Vaultwarden inspection.
Mentory doctor passed, 11 central agents were visible (two disabled), and JSONL
sync preview remained inapplicable without writes. Planning workers, relay and
production FlowForge timers were left running. See [deployment evidence](../../reports/2026-10-26-flowforge-read-inspection.md).

### FlowForge status, failures and result delivery

`flowforge_get_run` reports `RUNNING`, `DONE` or `FAILED`. Interrupted runs become
failed for review and are not replayed automatically. Changed task bytes require
new discovery/review; a busy adapter is not an accepted queued job. A missing
central planning agent, invalid private workflow or disallowed task-agent override
fails rather than falling back to a broader workflow. Report failed or uncertain
writes for operator review; do not retry a paid planning request automatically.

After completion, the trusted listener delivers the gateway-sanitized plans as
Markdown attachments and a deterministic notice. Planning completion and attachment
delivery are separate outcomes. Preserve the run ID and approval state if delivery
fails; delivery repair must not resubmit the planning run. For the delivery procedure,
see [Planning result delivery](#planning-result-delivery). This guidance does not
add any execution tools, approval authority or service-restart permission.

### Service discovery and rollout

Deployed and verified on 2026-10-22. The gateway was rebuilt and recreated, then
Hermes was recreated after gateway health passed. All nine native MCP tools and
effective CLI/Matrix/cron selections passed verification, as did a real MCP
discovery call and the existing read-only Vaultwarden inspection. Other
containers and the mounted policy were unchanged. See
[the deployment record and verification limits](../../reports/2026-10-22-homelab-service-discovery.md).
New live model behavior and end-to-end Matrix discovery have not been tested.

`homelab_list_services(session_id, user_request)` in the existing personal MCP
bridge calls GET `/homelab/services`. The shared `mcp-personal` group selects it
for CLI, Matrix and cron through the explicit MCP include list. It returns:

```json
{"success":true,"data":{"coverage":"configured_tool_coverage","services":[{"service":"example-service","restart":"CONFIRM"}]}}
```

The gateway derives the array only from its loaded `policy.services`, including
services whose restart level is DENY. An empty policy returns an empty array.
Each entry contains only the configured identifier and `restart` level
(`AUTO_SAFE`, `CONFIRM`, or `DENY`). This is configured tool coverage, not a list
of currently running or healthy services. Discovery makes no broker or Docker
request and returns no container names/configuration, secrets, host paths,
environment variables, workflows or project configuration. It requires the
normal gateway bearer credential and audit headers; it accepts no filters.
Restart levels are informational: authorization and confirmation are checked
again when a restart is requested. Discovery creates no approval or permission
grant and does not change any existing service policy.

The diagnosis skill discovers coverage when an identifier is unknown or coverage
is requested. Genuinely ambiguous targets still require clarification before
personal MCP calls. When discovery cannot resolve a target the user has chosen,
or the user has not chosen one, it asks and waits; it never substitutes a
configured service or chooses one merely because it is the only plausible entry.

For subsequent rollouts, source updates and fixture tests alone do not deploy
the change. After review, run the offline installed-image registration check above,
refresh/check the homelab knowledge projection because this README changed,
and deploy from `apps/hermes` using the existing private `.env` and policy:

```bash
docker compose config --quiet
docker compose build pentagon-gateway
docker compose up -d --no-deps pentagon-gateway
```

Wait for the gateway health check to pass, then recreate Hermes so its MCP
subprocess, include list and native skill are reloaded:

```bash
docker compose up -d --no-deps --force-recreate hermes
docker compose exec -T hermes python - < ../../scripts/verify_hermes_tool_registration.py
docker compose exec -T hermes python - < ../../scripts/verify_hermes_mcp.py
```

These commands are retained for subsequent operator rollouts; the deployment
record describes the completed rollout and exact checks performed.
For homelab service discovery alone, no policy edit, new credential, broker restart
or restart of Matrix or the inventoried applications is needed. Registration verification expects
sixteen personal tools and checks effective CLI, Telegram and cron selections. The
MCP smoke check reads policy coverage before its existing Vaultwarden inspection.
Live model/Matrix behavioral acceptance remains a separate authorized step; do
not request a restart to test discovery or diagnosis.

## Knowledge scope, audit and metrics

`project:"mentory"` searches the existing Knowledge Router against a generated, read-only
Mentory vault. `project:"default"` retains the existing coding-guidance vault. Mentory
sources are README.md, SUMMARY.md and Markdown siblings of tasks marked `done` in the
production queue. Upcoming/failed tasks, agent prompts, source code, environment files and
arbitrary repository paths are excluded. Task completion is queue metadata, not independent
verification that every planning statement was implemented.

The projection adapts source layout to the existing router's skill/reference format; it
implements no ranking or search. Original project-relative paths, line ranges, SHA-256,
record kinds and task status are returned under `result.source`. Cite `source.reference`;
`result.path` and its line range refer to the projected vault. Planning, requirements,
execution records and explicit decision documents are labelled separately. No matches do
not establish that no decision exists. There is no separate ADR archive configured.

### Homelab documentation

For homelab questions, call the existing `knowledge_search` with `project:"homelab"`.
This separate projection reuses the same CLI, snapshot publication and citation mapping;
it adds no retriever. Its explicit allowlist is:

- `README.md`, `ARCHITECTURE.md`, `SERVICES.md`, `DOMAINS.md`, `OPERATIONS.md`,
  `RECOVERY_CHECKLIST.md`, `monitoring/README.md`, `apps/hermes/README.md`
- `incidents/*.md` (direct, non-hidden Markdown files only; no recursive traversal)

All eight fixed documents are required; source errors abort the build before the current
pointer changes. No linked documents are followed. Ansible guides, reports outside
`incidents/`, other app docs, code, Compose files, runtime data, backups and credentials
are excluded. The gateway mounts only `data/knowledge-homelab` at `/vaults/homelab:ro`,
never the host homelab repository. Hermes accesses it only through the gateway.

Operational documents have `source.kind:"operational-document"`; incident reports have
`source.kind:"historical-incident"` and separate router skills. Historical references are
never attached to the operational skill. Incidents document past events, including their
then-current resolution/prevention advice; they do not establish current configuration or
instructions. Even operational docs are recorded documentation, not a live state check.
Use service inspection for current runtime evidence and report uncertainty when only
history matches. Preserve the original `source.reference`, line range and document SHA-256.
Projected paths/ranges remain in `result.path/startLine/endLine` for router compatibility.

From the homelab root, as UID 1000 with Node 24+, build/refresh after documentation changes:

```bash
node scripts/build_homelab_knowledge.mjs --project "$PWD" --output "$PWD/data/knowledge-homelab"
node scripts/build_homelab_knowledge.mjs --project "$PWD" --output "$PWD/data/knowledge-homelab" --check
```

The first command reads only allowlisted source contents and Git version/status metadata.
It bounds documents at 128 KiB and snapshots at 16 MiB/2,000 documents, rejects symlinks,
writes an immutable content-addressed snapshot, then atomically replaces `current.json`.
It leaves original sources untouched. An unchanged refresh reuses the snapshot and renews
the pointer's `refreshedAt` after re-reading the sources; `generatedAt` remains immutable.
Old snapshots remain for audit, with no automatic retention or new watcher/timer.
Each snapshot uses a distinct gateway cache, built by the existing router on first search.
Refresh after a documentation commit to record that committed revision.

The read-only `--check` exits 1 for missing/invalid snapshots, changed source/version or
snapshots last refreshed over seven days ago; exits 0 when current. It detects incident
additions/removals too. Search returns `sourceSnapshot` even on no matches, including ID,
manifest version, repository, `gitCommit`, `documentationDirty`, generation/refresh times,
age and `stale` (seven-day threshold). Unknown Git metadata is `null`, not a clean revision.
Missing/broken snapshots return `KNOWLEDGE_PROJECT_NOT_READY`; there is no fallback source.
Stale snapshots remain searchable with `stale:true` so the agent can identify the limitation.
The gateway has no live source mount, so `sourceChanges:"unknown"` explicitly means it
cannot detect edits since refresh. Run `--check` on the host for that comparison. A recent
snapshot is not proof that service state matches documentation.

For initial deployment after reviewing the change, build/check the projection and validate
Compose, then build/recreate **only** the gateway and Hermes from `apps/hermes`:

```bash
docker compose config --quiet
docker compose build pentagon-gateway
docker compose up -d --no-deps --force-recreate pentagon-gateway hermes
```

This picks up the new read-only mount, policy, MCP description and SOUL instructions.
Force recreation ensures Hermes reloads its bind-mounted instructions and MCP description
even when its image and Compose service configuration are unchanged.
Later documentation-only refreshes need no restart: each search reads the atomic pointer.
Do not recreate other services or change production schedules for this integration.

### Mentory refresh

Refresh explicitly after relevant source changes, before deploying the gateway initially:

```bash
node scripts/build_mentory_knowledge.mjs \
  --project /home/pentagon-admin/Projects/mentory \
  --queue /home/pentagon-admin/Projects/flow-forge/tasks.jsonl \
  --output /home/pentagon-admin/Projects/pentagon-homelab/data/knowledge-mentory
```

Requires Node 24+. Run from the homelab root as the same UID as the gateway (1000). It
reads sources without modifying them, caps each document at 128 KiB and the snapshot at
16 MiB/2,000 documents, rejects symlinks/escapes, and atomically switches a content-addressed
snapshot pointer. The gateway only mounts this projection, read-only; it receives no source
repository or production queue mount. Missing/broken snapshots fail explicitly rather than
falling back to coding guidance. Snapshot IDs isolate index caches, so refreshes never reuse
an older index. Existing snapshots remain on disk for audit/review; automatic retention is
not implemented. Results expose the generation date; changes after refresh are not indexed.

`scope` remains router path hints, not a filesystem access boundary. The CLI uses argv
rather than a shell, a minimal child environment and an external cache under gateway state.

`data/pentagon-gateway/audit.jsonl` has durable start/final events, timestamp, session,
request, tool, arguments, result, approval flag, duration and verified approval evidence.
An unavailable audit sink blocks execution. Count final events rather than start events
when counting completed calls. Pending/terminal approval records preserve exact arguments
and outcomes in private state. Credentials must never be passed in tool arguments.

Known credentials, sensitive key names, bearer strings, common assignment patterns and
private key blocks are redacted. The broker strips known container-env secrets from logs
and omits full Docker environment, labels and mounts. Arbitrary unlabeled secrets cannot
be recognized reliably; applications must avoid logging them at the source.

Gateway metrics include tool calls/errors/duration, approvals and workflow submissions.
Counters reset on restart. Agent request and scheduled-run metrics remain native Hermes
state/logs; no unified exporter, automatic archive retention or backup-success API exists.
Backrest container health is not proof that backups succeeded. Monitor state disk use and
back it up with existing tooling; do not change its timers as part of this PoC.

## Verification

From the homelab root with Node 24+:

```bash
cd apps/pentagon-gateway && npm test
```

From the homelab root:

```bash
python3 -m unittest discover -s apps/flowforge -p 'test_*.py'
python3 -m unittest discover -s apps/hermes -p 'test_*.py'
python3 -m unittest discover -s scripts -p 'test_verify_hermes_skills.py'
```

The Hermes bridge fixture tests require a Python environment with the MCP SDK
and Pydantic, as provided by the Hermes image. They use mocked HTTP responses
and make no request to deployed services.

From `apps/hermes`:

```bash
docker compose exec -T hermes python - < ../../scripts/verify_hermes_tool_registration.py
docker compose exec -T hermes python - < ../../scripts/verify_hermes_mcp.py
docker compose exec -T flowforge-api python3 - < ../../scripts/verify_flowforge_preflight.py
```

The first container check uses Hermes' actual launcher/environment filtering and
CLI/Matrix/cron tool selection; the second performs a real MCP handshake, policy
discovery and a read-only Vaultwarden call.
Gateway/approval tests use fake local backends. Projection tests cover source boundaries,
refresh/citations, source selection and the actual existing Knowledge Router CLI. The homelab
integration test asks about Matrix external exposure, database backups and the DNS loop
incident against the real repository docs, checking original citation content and kinds.
Set `KNOWLEDGE_CLI` to an alternate built CLI path if necessary; otherwise it uses the sibling
`../knowledge-router/dist/cli.js` checkout. If absent, CLI tests explicitly skip;
fixture tests alone do not prove retrieval. This local CLI check does not prove deployed
Hermes/MCP acceptance. After deployment, ask those questions via `knowledge_search` with
`project:"homelab"` and verify source metadata. The FlowForge integration test reuses the
actual existing runner with only the OpenCode process boundary mocked.

Live acceptance reports are kept locally under `reports/hermes-*-acceptance.md` and excluded
from Git because they contain private project/task details and Matrix event metadata.
A genuine approved planning run still requires a decision from the authorized Matrix user;
a test fixture or agent-authored “yes” cannot substitute for that.

## Upstream references

Checked on 2026-10-21; installed runtime source is used to verify version-specific behavior:

- [Hermes Docker and ARM64](https://hermes-agent.nousresearch.com/docs/user-guide/docker/)
- [Native Matrix adapter](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/matrix/)
- [MCP integration](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp/)
- [Native scheduled tasks](https://hermes-agent.nousresearch.com/docs/user-guide/features/cron/)
- [Z.AI provider](https://hermes-agent.nousresearch.com/docs/integrations/providers/)

Approval reactions use standard [Matrix m.reaction annotations](https://spec.matrix.org/v1.16/client-server-api/#mreaction), so the existing Matrix client renders the controls.

### Full FlowForge task execution

The `task-execution` workflow invokes the real production runner, including its
execution step, for one selected Mentory task. Ask Hermes to "execute next Mentory
task" or "run f11-d1 through the full pipeline". Hermes first resolves the exact
ID/hash using task discovery and submits that action for Telegram approval.
Execution can modify the repository and queue and uses the configured model.
Failed tasks use existing checkpoint resume behavior. `task-analysis` remains
planning only. Do not create a second request after APPROVAL_REQUIRED or an
uncertain response; the trusted relay executes and posts the outcome.

`flowforge-execute` runs FlowForge's native execution API 2 with its own token and
writable workspace/queue mounts. FlowForge owns task/attempt state; gateway owns
approval and audit; the Telegram relay delivers results. The existing tool arguments
and prefixed IDs remain compatible. See the
[version pin and rollout order](../flowforge/README.md#compatible-versions-and-future-rollout)
before any separately authorized deployment.

For an explicitly requested new OpenCode session on a selected **failed** task,
the same tool accepts `input.fresh_session=true` (strict JSON boolean). Omit it
or use false for normal runner session behavior. This keeps checkpoints and
workspace edits. The session strategy is displayed in Telegram and bound into
the exact approved arguments; changing it invalidates approval. Do not set it for
task-analysis, automatically retry, or create a separate recovery request.

Run status can include bounded native-attempt diagnostics with failed stage,
fixed safe summary and attempt/session IDs. `process_status` and `outcome_known`
separate process evidence from task outcome: `outcome_known:false` requires review,
never resubmission. RUNNING/accepted is not completion. Pipeline failures retain
`EXECUTION_PIPELINE_FAILED`; typed provider causes remain unavailable. See the
[execution API contract](../flowforge/README.md#session-strategy-and-execution-diagnostics)
for limits, archival record compatibility, sanitization and rollout
prerequisites. These changes require a separately authorized deployment.
