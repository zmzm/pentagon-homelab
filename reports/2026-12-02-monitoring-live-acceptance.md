# Monitoring rollout and live acceptance — 2026-12-02

Prepared commit: `2a72edc2eed9af3f9ea0867027cea8f28376b2b0`.
Installed on the existing host at 10:07 CET on 2026-12-02.

## Authorization and method

The user explicitly requested installation and live verification in this session.
Sandbox approval allowed read-only systemd/DNS access, but the root-only CA and
private monitor state required a privileged run and an OS sudo password. The user ran the reviewed
short helper commands in their terminal. No password, credential file or raw
provider response was provided to the assistant or subagents.

The installer checked the clean base/candidate revisions, ran candidate checks,
paused only `homelab-monitor.timer` and `homelab-telegram-status.timer`, waited for
existing oneshots to finish, privately backed up existing monitoring state files,
fast-forwarded the main checkout, checked the installed code, ran the monitor and
an isolated TEST delivery sequence, and restored the timers. It did not restart
application containers, install recovery units, run restores or apply full Ansible.
The units already pointed at the main checkout; no unit replacement or daemon reload
was necessary. Private backup: `/var/lib/homelab-monitor/rollout-backups/20261202T090708Z`.

## Observed checks

The candidate and installed collector both returned 17 checks: 15 OK and two
pre-existing critical results. Live Vaultwarden and Backrest HTTP checks passed
with HTTP 200 and local CA verification. Local Pi-hole returned the two configured
host addresses; Unbound returned a successful A answer for `example.com`.
The root filesystem was 2.7% used with about 874.8 GiB free. Backrest's latest
successful real backup was about 7.1 hours old. Running containers without a Docker
healthcheck still provide only running-state evidence.

The baseline collector independently reported the same two issues before rollout:

- `container:homepage`: no container named `homepage` exists in the inspected Docker inventory.
- `backup:recovery`: no scheduled recovery result exists. The recovery service and
  timer both reported `LoadState=not-found`; `Result=success` on a missing unit is
  not recovery evidence. These units were not installed or started during this stage.

The installed manual systemd monitor run completed in approximately 0.326 seconds,
with `Result=success` and `ExecMainStatus=0`. Both monitoring/status timers were
restored active. Note that service success means the checker/delivery run completed;
it does not mean all configured applications/recovery checks are healthy.

## Telegram and state

An isolated test used `/var/lib/homelab-monitor/telegram-test-rollout-20261202T090708Z`.
Problem, repeat and recovery phases returned 0, with 0 pending entries and 0 held
entries after each phase. Production state was not replaced with TEST state or reset. Existing
uncertainty/retry semantics and recipient identity were retained. No incoming human
message was forged to exercise `/status`.

Provider acceptance and human receipt are separate observations. The user confirmed
seeing the two TEST messages and subsequently confirmed that `/status` worked.
The full report body/counts were not independently captured from the chat. Natural
timer-run observations are recorded below.

## Natural timer observations

- At 10:12:12 CET, the first scheduled monitor run after installation completed
  with `Result=success` and `ExecMainStatus=0`; timer `LastTriggerUSec` matched
  that run and the timer remained active.
- At 10:12:23 CET, the private status listener also completed with code 0.
- At 10:17:22 CET, the second scheduled monitor run completed with
  `Result=success` and `ExecMainStatus=0`; `LastTriggerUSec` again matched and
  the monitor timer remained active/waiting.
- At 10:17:43 CET, the status listener completed with code 0 and its timer also
  remained active/waiting. Both natural monitor runs finished within the same
  displayed second, well inside the unchanged 90-second service timeout.

These observations come from read-only systemd metadata. A zero monitor exit
means checker/delivery completion, not that every health check passed. Per-check
health above comes from the explicit preflight/installed collector output.

## Remaining work

Resolve the missing Homepage service/scope and install/accept the independent
recovery schedule in separate, reviewed operational tasks. Do not suppress these
checks, fabricate recovery status, or run the recovery workload merely to clear the
monitor. See the monitoring README follow-up plan for independent heartbeat,
storage checks, additional application coverage, alert tuning, metric history and
backup/recovery objectives in the [follow-up plan](../monitoring/README.md#follow-up-sessions).
The generated knowledge snapshot was not rebuilt.
