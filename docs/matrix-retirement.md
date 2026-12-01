# Matrix retirement: repository change and separate host stage

Repository changes do **not** apply this plan. No retirement host service, schedule, private
configuration or data was changed for retirement. Execute the following only as a
separately authorized host maintenance stage. Retain dated reports as historical
records; they do not establish current deployment or acceptance.

## Repository result and compatibility

- Telegram relay imports `approval-relay.mjs` and `approval-messages.mjs`; neither
  depends on a retired transport. Gateway policy/approval/audit/run formats remain.
- Gateway still reads historical `matrixEventId`, `matrixRoomId`, `promptEventId`
  decision evidence. These fields do not require a homeserver. Audit is evidence,
  never replay input. Native Hermes sessions are retained, not rewritten.
- Matrix relay/client formatting and transport tests, service Compose/env example,
  Ansible role/playbooks/importers, backup/status units/scripts, health/dump checks
  and the inactive external endpoint monitor specification are removed.
- Monitoring retains journal plus Telegram, weekly Vaultwarden recovery and general
  Backrest/Restic mechanisms. SmallTV uses backup/recovery health without a retired
  database prerequisite. Its summary schema stays version 1; old extra keys can be
  ignored, and new readers require only backup/recovery entries.
- Cloudflare Tunnel remains for `vladjik.dev` → `127.0.0.1:9090`. Caddy, proxy network,
  unrelated routes, source mounts, production FlowForge queues/timers and all active
  Telegram/native state remain. The private tunnel config and gateway policy require
  separate host updates; repository templates do not alter them.

Source and persisted consumers checked: Telegram relay/formatter, gateway/broker
policy readers, restart/gateway/HTTP/delivery tests, Hermes selection/verifiers,
monitoring/status, SmallTV exporter/pages/alerts, recovery verifier, Ansible prepare,
service_configuration, cloudflared and scheduled_jobs roles. Historical credential
redaction fixtures and negative configuration tests intentionally mention Matrix.

## Preconditions and inventory gate

1. Record target identity, Git revision, images, container labels/mounts, installed
   timers and current listener processes privately. Do not print env/config/token
   values. Verify there is no second poller for any Telegram bot.
2. With authorized OS access inspect `data/hermes/cron/jobs.json`, native active work,
   `data/pentagon-gateway/approvals`, audit, `data/telegram-approvals`, any legacy
   `data/matrix-approvals`, and `/var/lib/homelab-monitor/{state,status}.json`.
   Never start actions merely to inspect them. Record statuses/counts, claims and
   hashes, not prompts, tokens or plan contents in public output.
3. Prepare a private job disposition table: existing ID, original record hash,
   enabled/completed state, current delivery, required/obsolete decision, intended
   Telegram bot/chat. Review *each* Matrix-targeted job including disabled jobs.
   Use the installed native cron schema/tool to update the existing ID's delivery
   only when still needed; disable obsolete jobs. Preserve schedule/timezone,
   completion history and fire claims. Never create replacements or use `run now`.
   Do not assume changing `TELEGRAM_HOME_CHANNEL` rewrites stored jobs. Confirm
   enabled job count and schedule identities before/after; leave completed one-shot
   jobs disabled. Unrecognized/running records block editing until reviewed.
4. Check PENDING/APPROVED/CONSUMED/UNCERTAIN approvals, relay `workflowPending`,
   non-sent deliveries, adapter RUNNING records and native `fire_claim`/running jobs.
   Let active work settle or record an explicit recovery disposition. Never clear
   or transfer old execution/delivery claims. Uncertain actions are not replayed.

At repository preparation, `data/hermes` was inaccessible due to OS permissions;
its jobs and active work were **not inspected or migrated**. No local
`data/matrix-approvals` existed. Consequently an exact job-ID disposition list and
legacy claim inventory are mandatory missing evidence, not an empty job list.
Do not proceed past this gate until the private table and recovery dispositions exist.

## Quiesce and create a verified private archive

Use a new archive directory outside active Telegram/native paths and outside the
checkout backup loop, e.g. `/srv/homelab-archives/matrix-2026-12-01`. Refuse an existing
archive directory; check free space. Keep root ownership and mode 0700, files 0600.
Store a second verified copy on independent storage before final data deletion.

Temporarily stop only the writers needed for a coherent archive:

- Disable/stop `homelab-matrix-status.timer` and `homelab-matrix-backup.timer` if
  installed; stop their identically named `.service` instances too.
- Pause `homelab-monitor.timer`, `homelab-telegram-status.timer` and their services
  while copying shared monitor state; record prior enable/active state for resumption.
- Wait for `homelab-recovery.service` to finish; pause its timer for the window.
- From `apps/hermes`, stop `hermes`, `telegram-approvals` and `pentagon-gateway`
  after in-flight work is settled. Preserve the broker/planner/executor unless
  active work requires an explicitly reviewed interruption.
- If present, identify the old relay by exact Compose labels
  `com.docker.compose.project=personal-agent`, service `matrix-approvals`; normally
  `personal-agent-matrix-approvals-1`. Stop this *verified exact* container. Do not
  run the old project with `up` or use orphan removal to find it.
- Stop `matrix-synapse` after verifying Compose project `matrix`, service `synapse`.
  While its PostgreSQL is still running, make a final consistent logical dump:

```bash
# Run inside a root shell with umask 077; output files stay private.
# Set these literal paths after verifying the target; do not source an .env.
retirement_archive=/srv/homelab-archives/matrix-2026-12-01
test ! -e "$retirement_archive" || exit 1
install -d -m 0700 "$retirement_archive"
docker exec matrix-postgres pg_dump -U synapse -d synapse -Fc > "$retirement_archive/synapse.dump"
docker exec -i matrix-postgres pg_restore --list < "$retirement_archive/synapse.dump" > "$retirement_archive/synapse.index"
docker stop matrix-postgres
```

Run only if the database exists. If it is absent, document that fact; if data exists
but no valid dump/cold-state recovery can be verified, data deletion remains blocked.
Restore the final dump into a disposable isolated PostgreSQL 16 container and verify
its schema before deletion; never restore it into production. Preserve the installed
image IDs/digests and PostgreSQL major version with the archive.

Archive the following **existing paths**, recording absent optional paths explicitly:

| State/configuration | Treatment |
| --- | --- |
| `data/matrix/` | Full stopped Synapse config/signing key/media, Postgres cold state and prior dumps |
| `data/matrix-approvals/` | Legacy prompts, sanitized plans and execution/delivery claims; never Telegram input |
| `data/hermes/` | Full stopped native home, jobs/sessions and old platform records; keep active copy |
| `data/pentagon-gateway/` | All approvals/run-related records and complete audit; keep active copy |
| `data/telegram-approvals/` | Coherent safety backup only; keep active copy and all claims |
| `data/monitoring/` | Both old credentials and Telegram safety backup; keep active Telegram files |
| `/var/lib/homelab-monitor/` | Old `status.json`/pending queue plus separate Telegram state backups |
| `apps/hermes/.env`, `apps/pentagon-gateway/policy.json` | Private configuration backup; keep active files |
| `apps/matrix/.env`, `ansible/vars/{matrix,synapse}.vault.yml` | Optional legacy credentials; archive privately |
| `data/cloudflared/` | Routing rollback copy and shared credential; keep active connector data |
| `/etc/systemd/system/homelab-matrix-{backup,status}.{service,timer}` | Installed definitions before removal |

Use `tar --acls --xattrs --numeric-owner` from the appropriate absolute base,
without following symlinks. Verify the archive by listing, SHA-256, full extraction
into a fresh private directory and comparison against stopped sources (`tar --compare`
also checks content). Validate JSON readability/counts in extracted jobs, approvals
and relay state; compare audit hash/size and check its JSONL parse. Preserve UID/GID
and modes. Store verification results privately. An archive file merely existing
or `pg_restore --list` alone is not full recovery evidence.
Keep verification extraction and archive read-only after validation. If copying
fails, resume unchanged services using recorded states and investigate; do not delete.

Also save original source definitions without checking out/resetting the live tree:
`git show 55def19:apps/matrix/docker-compose.yml` and the four legacy unit definitions.
Retain revision `55def19` for interpreting archived transport records; never start its
relay against current state for verification.

## Apply the reviewed repository configuration

1. Update saved jobs individually according to the reviewed table using the installed
   native cron management path under a controlled window. Verify records and claims
   again while the scheduler is stopped; no run/duplicate creation. Archive the table
   and resulting hashes. If safe native editing cannot be performed, leave obsolete
   jobs disabled and stop this stage before enabling the scheduler.
2. Remove only the `synapse`/`matrix-synapse` entry from private gateway `policy.json`
   after checking exact mapping; retain every unrelated service/workflow rule.
   Remove only unused `MATRIX_*` keys in private agent `.env` and native transport
   overrides, after reviewing their consumers. Preserve native history/session DBs.
3. In `data/cloudflared/config.yml`, remove only the ingress for
   `matrix.pentagonlab.org` → `http://127.0.0.1:8008`; preserve `vladjik.dev`, tunnel
   UUID, credential path, metrics and final 404. Review any extra live routes before
   using `cloudflared-config.yml` (its desired mapping must include every retained
   route). Validate ingress, then recreate/restart **only** cloudflared. Remove the
   exact obsolete DNS/public-hostname route in Cloudflare separately. Caddy has no
   tracked Matrix route; inspect private overrides before deleting anything else.
4. Remove the four archived Matrix unit files from `/etc/systemd/system`, then
   `systemctl daemon-reload` and `systemctl reset-failed` for these exact units if
   needed. Remove no general backup, Telegram or FlowForge units.
5. Validate `docker compose config --quiet` in `apps/hermes`. Build/recreate only
   `pentagon-gateway` and `telegram-approvals`, then reload Hermes for changed SOUL/
   skill mounts after job review. Retain all active volumes/claims. Do not deploy the
   broker or planner merely because their build context is shared. Reload the broker
   too when its private policy was changed in step 2.
6. Validate/apply `ansible/scheduled-jobs.yml` after reviewing prerequisites/menu
   side effects. It installs new monitoring/recovery sources and builds
   `homelab-recovery-client:v1`. Test that client's `cryptography` import and the
   isolated Vaultwarden recovery before accepting recovery coverage. No live restore
   test was performed during repository preparation. Reload/recreate SmallTV to load
   its changed exporter/pages/alerts. Resume only previously active intended timers.
7. Refresh/check the homelab knowledge snapshot **after final commit** using the
   Hermes guide's existing commands. Allowlisted documentation changed; the existing
   generated snapshot was not edited or rebuilt during repository preparation.

## Acceptance, then exact deletion

Record each observation and the deployed revision separately:

- Telegram conversation from the allowed user; other users/groups/bots denied.
- Fresh harmless approval and rejection via exact prompt, with stored session/action
  binding and one execution. Do not use a real restart or paid workflow for this test.
- Restart the relay in a controlled harmless fixture/acceptance case and verify no
  replay; inspect claims. Test uncertain delivery with fixtures, not a lost real action.
- Existing required schedules deliver to Telegram without duplicate IDs/firings;
  obsolete/completed jobs stay disabled. Do not replay old one-shot jobs for acceptance.
- Monitoring bot menu `/status`, automatic problem/reminder/recovery delivery and
  local journal; synthetic delivery checks only, no production outage injection.
- Sanitized planning documents and native execution result delivery, without
  re-executing old runs. Reuse fixture tests; any new paid task needs its own scope.
- All configured monitor checks, shared tunnel route, SmallTV backup/service pages,
  new backup and isolated Vaultwarden recovery. Confirm no Matrix listener, active
  route or enabled job requires the retired service.

Only after acceptance plus independent archive verification:

- Remove stopped `matrix-synapse`, `matrix-postgres` and the verified old relay
  container by exact name/ID. Do not use `docker volume prune`, `down -v` or
  `--remove-orphans`.
- Inspect `matrix-network` membership; remove only if no remaining consumers exist.
  Preserve `proxy`, agent/operations/upstream/egress networks and the tunnel.
- Delete only reviewed `data/matrix/`, legacy `data/matrix-approvals/`,
  `apps/matrix/.env`, `data/monitoring/matrix.json`, legacy
  `/var/lib/homelab-monitor/status.json` and obsolete Matrix Vault files. For the
  shared `state.json`, remove only archived legacy `pending` entries with the monitor
  stopped; keep check/reminder history. Preserve `telegram.json`,
  `telegram-status.json`, native Hermes home, gateway approvals/audit and all active
  Telegram files. Do not delete Matrix-named columns/fields from historical records.
- Revoke unused homeserver tokens/accounts and other Matrix-only credentials through
  their owning provider after checking all old consumers. The former agent and
  monitoring shared a bot; never rotate a shared unrelated token by name alone.
  Do not revoke Cloudflare Tunnel credentials or any Telegram bot token.
- Keep the private archive/audit readable for investigation with recorded image and
  schema provenance. Historical backups remain subject to normal retention; do not
  rewrite/prune the shared Restic repository as part of retirement.

Rollback before deletion restores reviewed configuration/services and routes from
the private archive, preserving **current** Telegram/gateway claims and job edits.
Never restore stale active state to force a retry. After deletion, recovery is an
explicit archive restore, not automatic old-action or delivery replay.
