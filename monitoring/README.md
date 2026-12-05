# Lightweight server monitoring

`homelab-monitor.timer` runs `scripts/monitor.py` every five minutes. Configuration
is versioned in `monitoring/config.json`. Detailed results remain in the local
journal. Telegram includes severity/category counts plus fixed, allowlisted names,
reasons and next steps; it never forwards raw check messages.

## Coverage

- Deployed resource checks: root disk warning at 85%;
  critical at 95% or below 2 GiB free; inode warning at 85% and critical at 95%.
  Root must be the configured mount. Available RAM warns at 10% and becomes
  critical at 5%, including the boundary. See [resource preparation](#disk-and-memory-preparation).
- Ten deployed containers, including the personal-agent gateway
  (see [gateway coverage preparation](#gateway-coverage-preparation)).
  Missing, stopped and unhealthy are immediately reportable.
  `container_start_grace_seconds: 180` allows a recent Docker `StartedAt` while
  health is `starting`. During grace, `/status` and `--check` report a warning,
  automatic alerts/reminders for that container wait, and an existing incident is
  retained without sending a false recovery. At expiry, or with an invalid/future
  start time, `starting` is critical. A healthy Docker result ends the incident;
  running without a Docker healthcheck still does not establish application health.
- Vaultwarden `/alive` and Backrest `/` through local Caddy, with the local CA and
  hostname verified. Both require HTTP 200; redirects and TLS errors fail. These
  prove endpoint availability, not login, decryption or a successful backup.
- Pi-hole at `127.0.0.1:53`: `vault.home.arpa` must return at least one A record,
  with every returned A address in `expected_addresses` (LAN or Tailscale host IP).
  The addresses reflect the restored Pi-hole local hosts file; review them before
  rollout or a host/network move. Either or both configured addresses are valid.
- Unbound at `127.0.0.1:5335`: `example.com` must return a successful, nonempty A
  answer. Public IPs are deliberately not pinned. A cached answer does not prove a
  fresh recursive traversal or DNSSEC validation. This probe depends on public DNS.
- Backrest latest completed real backup and 36-hour freshness; pending/dry runs do
  not hide failure or count as recovery evidence.
- Weekly isolated backup/Vaultwarden recovery: failed, stale, future or stuck results.

Homepage was intentionally retired by the owner on 2026-12-02 and is no longer
monitored. Its old Telegram name remains readable for retained queue entries;
removing a check does not send a false recovery or replay historical alerts.
The atomic config update is read on the next timer run or fresh `/status`; no
service restart is required. Retirement validation passed 56 offline monitoring
tests plus a fixture check of the 16-check inventory, no false recovery and retained
Homepage queue readability. The original 17-check live report remains historical.
The gateway extension covers the personal-agent gateway's existing Docker health
check; Hermes itself and SmallTV containers remain outside this scope. Public routing, client-side DNS
paths, TCP DNS, comprehensive DNS correctness, backup integrity beyond the isolated
recovery test, and host availability from outside are not proved by these checks.
[External monitoring](EXTERNAL_MONITORING.md) remains deferred.

HTTP probes default to `expected_status: 200`; an optional `expected` string also
requires an exact stripped body match, including an explicitly empty body. Curl
has a five-second request limit and a seven-second subprocess limit. DNS uses
`dig` from the existing `bind9-dnsutils` host prerequisite, ignores `.digrc`, pins
the server/port, disables search expansion and uses one A query with a two-second
query timeout and four-second subprocess limit. DNS uses UDP only; truncated
responses fail instead of silently switching transports. Curl ignores `.curlrc`.
DNS/HTTP exceptions are isolated
per check and expose only a safe failure category. Lists are capped at four HTTP
and four DNS targets; this bounds added probe work within the existing 90-second
service budget. Slow dependencies or filesystem I/O still need live observation.

## Telegram notifications

`notification.type` is `journal`; `notification.telegram.enabled` enables the separate
monitoring bot. Restore root-owned mode-0600 `data/monitoring/telegram.env` with literal
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_ID` and `TELEGRAM_CHAT_ID` settings. Never source or
print this file. IDs may be resolved privately from it; examples contain no real token.
This bot must be distinct from Hermes conversation and approval bots.

Local checks/reminders live in `/var/lib/homelab-monitor/state.json`. Telegram has
separate version-1 alert state in `telegram.json`. Existing old `pending` entries in
`state.json` are preserved as archival evidence and never sent to Telegram. Archive
them during the [retirement host stage](../docs/matrix-retirement.md).

State changes, recovery and six-hour reminders enqueue bounded HTML-escaped summaries.
Up to eight checks per summary include operator-approved service names, fixed reason
codes rendered as text and fixed next steps. Unknown check names remain category-only;
arbitrary messages, URLs, paths and upstream bodies are never copied. More checks
remain represented in category counts and are available in the local journal.
Claims are saved before sends; ambiguous responses/interrupted claims become uncertain
and are not replayed. Only explicit rate-limit rejection retries, at most three
attempts. Up to 100 pending entries are retained; a full queue does not advance reminder
history and remains a visible delivery failure. Keep claims and credentials across
restarts; stop the relevant poller before manual review. Local journaling continues
when Telegram is unavailable. Errors expose categories, never upstream bodies/tokens.

## Telegram status command and menu

The monitoring bot's **Menu** button lists `/status`. Both `/status` and `!status`
return fresh configured service, endpoint, disk and backup checks, plus host RAM
usage from `/proc/meminfo` (used = total minus available). Healthy container
running state still does not establish application health or backup recovery.
The timestamp uses Europe/Warsaw. This explicitly requested report includes all
configured service names and bounded check details, beyond the automatic allowlist.
It never includes credentials, logs or raw provider errors. Reports are
HTML-escaped and bounded; exceptionally large inventories show an omission note.

Only a fresh, original message from the configured numeric human user in that
same private chat qualifies. Bots, groups, other users, forwarded/edited messages
and arbitrary commands are ignored. No model, shell command text or gateway write
is invoked. The menu is scoped to this private chat, not all bot users.

`homelab-telegram-status.timer` polls every 15 seconds. One fresh report answers a
burst of commands in a poll; the first poll discards historical updates. This is
the only poller for the monitoring bot; keep Hermes and approval bots separate.
An existing webhook causes failure rather than automatic deletion.

The separate root-only `/var/lib/homelab-monitor/telegram-status.json` uses schema 1
and binds bot/recipient identity, incoming cursor and frozen reply text. A host-local
lock serializes listener runs. Cursor/reply intent and send claims are saved before
dispatch. Interrupted or ambiguous sends are held as uncertain, never automatically
replayed; send a new command for a new report. Only explicit rate-limit rejections
retry, at most three attempts with delay. Up to 100 pending/held replies are retained;
a full queue stops cursor advancement while eligible work drains. Review held state
with the listener stopped; never delete delivery claims to force a replay. Existing
alert/reminder state, archived legacy status records and Telegram alert state are unchanged.

Install just the listener/menu on an existing configured host:

```bash
sudo systemd-analyze verify monitoring/homelab-telegram-status.service monitoring/homelab-telegram-status.timer
sudo python3 -B scripts/telegram_status.py --configure-menu
sudo install -m 0644 monitoring/homelab-telegram-status.service monitoring/homelab-telegram-status.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start homelab-telegram-status.service
sudo systemctl enable --now homelab-telegram-status.timer
```

The scheduled-jobs Ansible role also includes this listener when Telegram is enabled.
Rollback stops/disables `homelab-telegram-status.timer` and retains its private state;
automatic alerts continue independently. API reference: [Telegram Bot API](https://core.telegram.org/bots/api#setchatmenubutton).

## Commands and checks

```bash
# Fresh checks without changing queues or sending messages:
sudo python3 -B scripts/monitor.py --check
sudo journalctl -u homelab-monitor.service --since today
systemctl list-timers homelab-monitor.timer homelab-telegram-status.timer homelab-recovery.timer
# Offline regressions:
python3 -m unittest discover -s scripts -p 'test_monitor*.py'
python3 -m unittest discover -s scripts -p 'test_telegram_status.py'
python3 -m unittest discover -s scripts -p 'test_recovery*.py'
```

## Installation and rebuild

Use `ansible/scheduled-jobs.yml` after its prerequisites are restored; review preview
before live application. It installs monitor, private Telegram status and recovery
units, verifies staged units and builds an independent recovery client when absent.
It does not retire already installed legacy units: the explicit host plan handles
those units and archives their state first. Keep common monitoring/Telegram state.

## Weekly recovery verification

`homelab-recovery.timer` runs the latest local snapshot verification with
`--vaultwarden-app`, using only private restored copies and network-isolated containers.
`scripts/recovery-client/Dockerfile` supplies Python/cryptography independently of any
retired service. See [backup operations](../OPERATIONS.md#backup-recovery-verification).
No replacement-host, real-user decryption or external backup acceptance is implied.
Dated [reports](../reports/) retain earlier deployment/acceptance observations.

## Configuration compatibility and rollout

The December 2026 probe/notification changes were installed on 2026-12-02.
See the [live acceptance report](../reports/2026-12-02-monitoring-live-acceptance.md)
for the original 17-check observation and two pre-existing Homepage/recovery issues.
After the owner's subsequent Homepage retirement decision, the configured inventory
has 16 checks. The recovery issue remains open. The five-minute timer, 90-second service timeout, disk thresholds,
backup/recovery freshness limits and reminder interval are unchanged.

Consumers are `monitor.py` (scheduled run and `--check`), `telegram_status.py`
(`/status` calls the same collector), and the Ansible `scheduled_jobs` role.
New optional configuration fields are `container_start_grace_seconds` (integer
0–600, default 0), `http[].expected_status` (2xx integer, default 200), and `dns`
(default empty). DNS entries require a unique short `id`, literal IP `server`,
integer `port`, DNS `name`, and optionally 1–8 IPv4 `expected_addresses`.
Older configuration remains readable; redirects previously accepted by curl are
now failures unless the endpoint returns the expected successful status directly.

`state.json` keeps existing checks, reminder timing and archived `pending` records.
`telegram.json` remains version 1. New queue items optionally carry bounded
`details` containing allowlisted keys/reason codes; existing queued summaries load
without details. Category summary strings retain the old format, including DNS
under Service endpoints. The prior reader ignores the optional details and can
still read the new queue. Delivery claims, attempt counts, uncertainty and identity
binding are unchanged. `telegram-status.json` and bot menu/cursor formats are unchanged.
An old collector ignores new DNS settings and grace, so rollback reduces coverage.

Offline validation on 2026-12-02: 56 monitoring/Telegram tests and 11 status-command
tests passed, as did `scheduled-jobs.yml --syntax-check` and `git diff --check`.
The repository config passed probe validation with 17 configured checks. An isolated
old/new reader check against baseline `d0c739b` confirmed that a new DNS queue item
loads in the prior reader, and an interrupted claim remains uncertain with the
same ID/attempt count after rollback and re-upgrade. These checks used fixtures;
no production DNS/HTTP probes, Telegram requests, installation or restarts ran.

Before a later authorized rollout:

1. Inspect actual unit `ExecStart` paths and installed revision. A timer may execute
   directly from the checkout; merging there can activate code on its next run.
   Develop in a separate worktree and coordinate publication of scripts/config.
2. Verify dig, the restored Caddy CA, both HTTP endpoints, Pi-hole's configured IPs,
   Unbound listener and normal monitor run duration without changing delivery state.
3. Apply the reviewed scripts/config through the established host procedure.
   The full scheduled-jobs playbook also manages recovery and the Telegram menu;
   do not run it solely as an unreviewed monitor-only shortcut.
4. Observe at least two timer runs and private `/status`; separately authorize an
   isolated TEST Telegram problem/repeat/recovery sequence. Provider acceptance
   does not establish that the human read it. Do not stop production applications
   to manufacture an outage.
5. If rollback is needed, restore the previous scripts and config together, retaining
   all private state and claims. Never delete queue/cursor files to force delivery.

## Follow-up sessions

| Workstream | Preparation and decisions | Acceptance evidence |
| --- | --- | --- |
| Original deployment evidence | Installed on 2026-12-02; see the linked live acceptance report. Keep future rollout reviews explicit about actual unit paths, prerequisites, local addresses and Telegram effects. | At acceptance: 17 checks, 15 OK and two existing issues retained. TEST receipt and `/status` were confirmed by the user; two natural timer runs completed with code 0. The later Homepage retirement reduces current coverage to 16 checks. |
| Recovery schedule — isolated application acceptance passed | [Rollout on 2026-12-02](../reports/2026-12-02-recovery-schedule-rollout.md) installed/enabled the units; the next scheduled run was observed as December 6. [Token-mode correction](../reports/2026-12-02-cloudflared-recovery-mode.md) fixed the obsolete Cloudflared prerequisites. [Client fixes and live acceptance](../reports/2026-12-03-recovery-client-diagnostics.md#successful-live-acceptance) cover the registration flow and Vaultwarden 1.37.5 cipher ownership field. [Preparation](../reports/2026-12-02-recovery-schedule-preparation.md) records resource limits. Keep the timer and recovery monitor enabled for future regressions. | The owner’s December 3 run at 17:20:32–17:20:39 CET passed restored-file/SQLite, UI/login and encrypted-item write/read/sync checks; original row counts and signing key were preserved, and the temporary server was removed. Actual wrapper status was `success` with fresh `last_success_at` equal to completion. This closes the isolated application test; replacement-host/off-host/ingress recovery and later monitor/Telegram observation are not established by this run. |
| Homepage retirement cleanup | Scope resolved by the owner on 2026-12-02: no future use, container check removed. Retained Compose/Ansible/data, Caddy route/default route check, DNS records and widget integration need a separate coordinated cleanup. Keep Pi-hole Adapter for SmallTV and the shared CA path used by other services. | No stale dashboard routing/check prerequisites or accidental explicit redeployment; unrelated services and retained delivery records remain valid. No Homepage recovery is planned. |
| Independent monitoring and heartbeat | Choose a second device or external service, its notification account and a suitable reachable target. Specify heartbeat frequency, grace, maintenance windows and what constitutes a completed monitor run. Do not expose private dashboards just for probing. | An isolated missed-heartbeat scenario alerts without help from the homelab host. An external probe covers its intended route. Recovery is visible; a second notifier is considered if Telegram is a shared failure dependency. |
| Disk and host resources — deployed and observed | [Resource acceptance](#disk-and-memory-preparation) records verified root/Docker/backup storage, inode and available-RAM thresholds, SMART health and two natural timer runs on December 5. Growth trends, sustained memory pressure and independent backup storage remain separate follow-ups. | Offline fault/recovery scenarios pass; two host runs reported 18 checks and no problems. No storage fault or new incident delivery was induced. |
| Additional application coverage | [Gateway coverage](#gateway-coverage-preparation) is deployed after owner authorization on December 5; rollout observations are recorded below. Decide whether Hermes/SmallTV and other currently container-only services are critical. Identify stable read-only readiness endpoints, expected bodies, auth boundaries, and a LAN/client-side DNS vantage point. Extend the Telegram name allowlist explicitly. | A process that runs but cannot serve its intended health endpoint is detected; checks do not invoke paid models, approve actions, write application data or leak credentials. |
| Alert tuning after observation | Review real alerts and normal restart times; choose debounce for transient network failures, dependency grouping, reminder severity and maintenance behavior. Account for the five-minute cadence before requiring consecutive failures. | A documented detection-time target; independent failures remain visible; a Caddy or DNS outage does not create an unmanageable burst; recovery is never announced during startup grace. |
| Metrics history and dashboards | Decide whether trend analysis justifies Prometheus/node_exporter/Grafana. Budget RAM/CPU/disk, retention, label cardinality, access control, and configuration backups. Keep metric endpoints private. | Useful host/service trends within resource and retention budgets; disk exhaustion is bounded; dashboards help diagnose actual incidents; existing alerts and independent heartbeat remain functional. |
| Backup/recovery objectives | Agree acceptable data loss and recovery time, compare real schedules/durations with 36h/192h/35min limits, and choose off-host copy and replacement-host restore scope. | Fresh successful backups and isolated restore evidence meet those objectives; separately observed off-host/replacement-host recovery supports claims beyond the current local test. |

Keep these workstreams separate from historical acceptance reports. Updating tracked
documentation can make the generated homelab knowledge snapshot stale; a later
authorized refresh should reconcile it, without editing generated snapshot files.

## Disk and memory preparation

The 2026-12-05 resource change was prepared in a separate worktree, because the
documented systemd units execute scripts directly from the main checkout.
Publishing there activates code on the next timer run. Resource rollout and
acceptance are recorded below: the deployed inventory has 18 checks, including
SMART health.

`disk` retains its existing check key and byte thresholds. Optional paired
`inode_warning_percent`/`inode_critical_percent` enable inode checks; unknown or
zero inode capacity then fails visibly. Leave them absent on filesystems such as
FAT that do not report inode capacity. Configured `required_mount` is checked using
the opened directory's Linux mount ID and `/proc/self/mountinfo`, including bind
mounts. Capacity is read through the same descriptor, so unmounting a directory
cannot silently substitute the parent filesystem. A missing path, unreadable
mount metadata or invalid capacity is critical. Mount identity is evaluated in
the collector's namespace; it does not pin a filesystem UUID or prove disk health.

Up to four optional `disks` entries use the same fields, plus a unique `id` and
mandatory `required_mount`. For example, after confirming an actual separate
backup mount, add:

```json
{
  "id": "backup",
  "path": "/mnt/backup/repos",
  "required_mount": "/mnt/backup",
  "warning_percent": 85,
  "critical_percent": 95,
  "minimum_free_gib": 2,
  "inode_warning_percent": 85,
  "inode_critical_percent": 95
}
```

This example is not enabled. Nested mounts under a configured path must be
configured as their own required mount; an unexpected mount fails conservatively.
Additional results use `disk:<id>`. Automatic Telegram summaries include their
Disk space count, without sending configured paths or arbitrary IDs as details.

Optional `memory` uses Linux `MemAvailable`, including reclaimable cache, rather
than `MemFree`. At 10% available RAM it warns; at 5% it is critical. Missing or
invalid observations fail independently from disk and application checks. This
is a snapshot at the five-minute cadence, not sustained PSI, OOM history or swap
pressure monitoring. The existing private `/status` RAM line remains compatible;
its fresh check list also includes the configured memory result.

Host read-only verification on December 5 confirmed `/` on `/dev/nvme0n1p2`
(ext4, rw), DockerRootDir `/var/lib/docker`, and Backrest bind mounts for
`data/backrest/{cache,config,data,tmp}`, `backups:/repos` (rw), and the project
root at `/userdata/homelab` (ro). Docker storage and the backup repository both
resolve to the root filesystem; the configured `/` check covers their byte and
inode capacity. Local backup storage shares the source disk's failure domain;
this observation does not establish an independent copy. No second disk check
is enabled. The installed timer services execute scripts from
`/home/pentagon-admin/Projects/pentagon-homelab`, not the preparation worktree.

Optional `smart: {"device": "/dev/nvme0n1"}` enables the `smart` health check.
It invokes `/usr/sbin/smartctl -H DEVICE` with a 15-second timeout and no self-test
or device mutation. Configuration accepts an absolute NVMe namespace device.
The root system service needs no sudo; a manual unprivileged check requires the
operator's separate device permissions. Missing tools, denied access, timeouts,
nonzero status or absent explicit PASSED output are critical observation
failures; exit bit 3 reports failing health. Raw device output is never sent in
Telegram. The allowlisted detail is `Drive health`, under the existing generic
Health check summary category.

The Lexar NM790 reported PASSED with exit 0 for `-H`. The broader `-a` returned
exit 4 because reading its self-test log failed with Invalid Field in Command,
although the health data reported no critical warning or media errors. Using
`-H` avoids that unsupported log without ignoring errors from the selected
command. This check covers the drive's reported overall health, not temperature,
wear trends, historical error counts, or a full media test.

Before rollout, read actual host unit paths, `findmnt`/byte/inode observations,
DockerRootDir and Backrest storage mounts, then confirm thresholds and applicable
SMART support. Publish the collector, Telegram projector and config together
through the established scoped host procedure; preserve all state and claims.
Observe at least two natural timer runs and review the new result locally.
The full scheduled-jobs playbook also changes recovery/menu resources; do not
use it as a monitor-only shortcut. This change made no Telegram requests.

Compatibility: old configs keep byte-only checks, and absent `memory`/`disks`/`smart`
adds no checks. `state.json`, Telegram schema 1, check identity, reminder clocks,
delivery claims and private `/status` reply state retain their shapes. Existing
queue entries load in the new reader. New optional detail keys/reason codes
(`memory`, `smart`, `mount_missing`, `disk_capacity`, `inode_capacity`,
`memory_low`, `smart_failed`, `smart_ok`) are
an extension of the Telegram reader allowlist: the previous reader rejects
queued details containing them. Roll back thresholds/collector only while
retaining this compatible projector, or review retained queue contents before
an older-reader rollback. Do not delete, reset or replay pending/uncertain claims.

Offline verification: 70 monitoring/Telegram tests and 11 status-command tests
passed. Fixtures cover mount ID mismatch/bind mounts, same-descriptor capacity,
byte/inode thresholds, unsupported inode reporting, invalid config, low/unavailable
RAM, isolated failures, recovery, redaction and new-reader queue round trips.
SMART fixtures also cover failing health, denied access, malformed/unknown output,
nonzero status despite PASSED, signal termination, timeout isolation, recovery,
and retained Telegram queue round trips. Direct read-only resource calls also passed in the agent namespace, without
collecting application checks, changing monitor state or sending notifications.

Host rollout acceptance on December 5, 2026 (Europe/Warsaw): the clean primary
checkout was fast-forwarded from `3470546` to `c1edd29`, including prepared
resource commit `5f67584`. No unit, timer, service or container was restarted;
existing state and delivery claims were left in place. Direct resource reads
reported 873.9 GiB free, 1.2% inode use and 81.5% available RAM. Natural timer
runs at 20:15:48 and 20:20:50 each logged `CHECK 18 checks; 0 problems; 0 alert
changes/reminders` and `Telegram delivery: 0 pending; 0 require review;
queue_full=False`. The service result was success with exit status 0. These runs
confirm collection and state processing, including the enabled SMART health
check; they do not exercise delivery of a new incident. No synthetic Telegram
message, recovery job or independent-backup test was triggered.

## Gateway coverage preparation

Prepared on December 5 in a separate worktree and published after owner
authorization at 21:56 CET. The config adds
`personal-agent-pentagon-gateway-1`, the Compose-generated name for project
`personal-agent`, service `pentagon-gateway`, instance 1. This raises the deployed
inventory from 18 to 19 checks. Follow-up read-only host inspection on December 5
at 21:53 CET confirmed the actual name using `sudo -n docker ps` and
`sudo -n docker inspect --format '{{json .State}}' personal-agent-pentagon-gateway-1`.
The container was running with `Health.Status: healthy`, zero failing streak and
five retained successful healthcheck exits. The sandbox blocked sudo, but approved
host execution succeeded; the earlier socket-permission limitation no longer
blocks this preflight. Health inspection alone did not publish the monitor config;
the later authorized fast-forward of the primary checkout from `b448476` to
`ce47547` published the config and Telegram projector together. No unit, timer,
service or container was restarted; existing state and delivery claims were retained.

The collector uses the existing Docker inspect path and startup grace. The
gateway's existing healthcheck requests its private `/health` every 20 seconds
with a five-second timeout and three retries. It checks HTTP process liveness:
the handler returns `alive` without testing broker, retrieval, model providers,
approvals, Telegram or Hermes. No published port, authenticated tool call or
new container execution is added by the monitor.

Telegram explicitly allows this check under the fixed name `Personal agent
gateway`. Existing monitor state, private `/status`, and SmallTV's config-driven
summary keep their formats; the new container key is additive. Retained queue
items and claims are preserved. Publish config and Telegram projector together;
an older projector omits the new named detail while retaining category counts.
Rollback both files together and retain all state; removing coverage does not
announce recovery.

Follow-up offline verification passed 71 monitoring/Telegram tests, 11 private
status-command tests and all 30 SmallTV tests. The added fixture
exercises configured Docker inspection with missing, stopped, unhealthy and
healthy gateway states, incident deduplication, queue save/load and recovery.
No real Docker or Telegram call is made by these tests. Host preflight also
confirmed that the enabled timer executes this repository's primary checkout;
its 21:51:52 CET run still reported 18 checks, zero problems and no pending or
held Telegram deliveries. Two natural runs after publication, at 21:56:59 and
22:02:02 CET on December 5, each reported
`CHECK 19 checks; 0 problems; 0 alert changes/reminders` and
`Telegram delivery: 0 pending; 0 require review; queue_full=False`, with service
exit status 0. These runs confirm the deployed 19-check collection and state
processing; they do not exercise delivery of a new incident. A private `/status`
reply requires a fresh owner command and was not exercised; no Telegram update
or production outage was manufactured for this rollout. No knowledge snapshot
refresh was performed; the generated homelab corpus may remain stale until a
separately authorized refresh.
