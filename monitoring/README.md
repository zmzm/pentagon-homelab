# Lightweight server monitoring

`homelab-monitor.timer` runs `scripts/monitor.py` every five minutes. Configuration
is versioned in `monitoring/config.json`. Detailed results remain in the local
journal. Telegram summaries contain severity/category counts, not raw check details.

## Coverage

- Root disk: warning at 85%; critical at 95% or below 2 GiB free.
- Ten core containers: missing, stopped, unhealthy or starting are reported;
  running without a Docker healthcheck does not establish application health.
- Vaultwarden `/alive` through local Caddy, with the local CA and hostname verified.
- Backrest latest completed real backup and 36-hour freshness; pending/dry runs do
  not hide failure or count as recovery evidence.
- Weekly isolated backup/Vaultwarden recovery: failed, stale, future or stuck results.

Hermes and SmallTV containers are outside this scope. Public routing, DNS correctness,
backup integrity and host availability from outside are not proved by these checks.
[External monitoring](EXTERNAL_MONITORING.md) remains deferred.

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
The timestamp uses Europe/Warsaw. Unlike automatic category/count summaries,
this explicitly requested report includes configured service names and check
details. It never includes credentials, logs or raw provider errors. Reports are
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
