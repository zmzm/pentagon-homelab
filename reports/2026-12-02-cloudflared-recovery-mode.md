# Cloudflared token-mode recovery correction — 2026-12-02

The owner clarified that Cloudflared had migrated to a remotely managed tunnel
token. The earlier conclusion that missing local config/JSON meant incomplete
backup coverage was incorrect: the verifier still required the old deployment
artifacts. This follow-up corrects the interpretation in the
[rollout report](2026-12-02-recovery-schedule-rollout.md).

## Protected read-only evidence

- Tracked Compose declares `TUNNEL_TOKEN` interpolation, no data mount, and a
  `tunnel ... run` command without `--config`.
- Sanitized host Docker inspection confirmed the container is running, its
  token environment value is nonempty, `--config` is absent, and it has no mounts.
- The latest tagged snapshot, dated 2026-12-02 03:00 CET, contains a regular
  nonempty `apps/cloudflared/.env`, one token assignment, and token-mode Compose.
- After the verifier correction, the host token prerequisite validated. The
  snapshot's token file and Compose were compared in memory and both match the
  validated host files. No tokens, hashes, prefixes or raw configs were emitted.
- The diagnostics agent could not access Docker under its privilege restrictions;
  the primary performed the protected reads. No Cloudflared restart, token
  rotation, backup change, fresh snapshot or Cloudflare API operation occurred.

## Change and compatibility

`scripts/verify-backup.py` now chooses Cloudflared requirements using the restored
Compose environment. The current token mode requires a regular nonempty private
environment artifact with one nonempty literal `TUNNEL_TOKEN` assignment. Missing,
empty, duplicate, malformed and externally interpolated values fail safely.
The check also rejects linked files/parent directories. Old locally managed
snapshots retain config and credential-JSON checks; missing token prerequisites
cannot fall back to those checks to manufacture success.

Consumers are the standalone verifier and the scheduled `recovery_test.py`
wrapper; the monitor and Telegram status continue reading the existing status
format. No status schema, timestamps, previous success records or thresholds
were changed. The restored Compose file is now an explicit prerequisite.
The weekly unit reads the script directly from this checkout, so the correction
is effective there without a container/service restart. A rollback to the older
script can read the same state but would again reject token-only snapshots.

Cloudflared Ansible deployment/configuration roles still implement local mode.
Their documentation now identifies that incompatibility; they were not run or
rewritten as part of this recovery-verifier correction.

## Validation and remaining acceptance

Offline checks passed: six new Cloudflared recovery tests, six existing
`test_recovery*.py` tests, two service-configuration tests, scheduled-jobs Ansible
syntax validation and `git diff --check`. Tests use synthetic secrets and no
Docker, network or real restore.

A repeat of the already authorized isolated service ran 12:49:36–12:49:42 CET.
It passed the required-file and Vaultwarden SQLite integrity checks, proving
that the same snapshot works with token-mode prerequisites. It then failed with
`CalledProcessError` in the application test; service exit code was 1, status
remained failed/0600, and recovery monitoring remained critical.

Read-only Docker events confirmed that the disposable Vaultwarden started and
its healthcheck exited 0. The synthetic client then exited 1. Both containers
were destroyed; the server's exit 137 followed forced cleanup and is not by
itself evidence of an out-of-memory failure. Captured client stderr was not
retained by the existing wrapper, so the client failure's exact cause remains
unverified. Full successful recovery acceptance remains open for that issue.

Token presence does not establish current token validity or recovery of remotely
managed ingress. The test did not contact Cloudflare or production Vaultwarden.
No generated knowledge snapshot was refreshed.
