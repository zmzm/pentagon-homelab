# Recovery schedule rollout — 2026-12-02

Update: [token-mode investigation and verifier correction](2026-12-02-cloudflared-recovery-mode.md)
showed that the missing legacy Cloudflared files were expected. The token is in
the snapshot; the initial interpretation as missing backup coverage was incorrect.

Follow-up to [preparation](2026-12-02-recovery-schedule-preparation.md).
The owner provided a successful host check-mode result (`ok=33 changed=6
failed=0 skipped=8`), then explicitly authorized installation and an initial
isolated test with the documented resource/time limits and catch-up possibility.

## Installation

`ansible-playbook scheduled-jobs.yml` completed on the host:
`ok=36 changed=7 unreachable=0 failed=0 skipped=5`.
Prerequisite checks, client-image provisioning, staged unit validation,
Telegram menu configuration/verification and activation/boot enablement of all
three managed timers completed. The recovery service/timer were newly installed.
No application container restart was requested by this rollout.

The installed timer's next run was observed as Sunday 2026-12-06 04:58:28 CET.
Immediately after installation the service had empty start/exit timestamps, so
no catch-up test had run. The primary then started exactly one initial test via
`sudo -n systemctl start --no-block homelab-recovery.service`.

## Initial verification

The service ran from 12:29:26 to 12:29:31 CET and failed with
`Result=exit-code`, `ExecMainStatus=1`. Private status recorded `failed`,
`error_type=RuntimeError`, duration approximately 4.8 seconds. Status-file mode
was 0600, owned by root:root. The recovery-only monitoring evaluator returned
`critical`; the failure was not hidden or replaced with a fabricated success.

## Diagnosed failure

The private log showed Restic restoring 16,787 files (649.219 MiB) and verifying
11,752 files, but no `PASS: full restore verified` marker. The wrapper suppresses
exception text to avoid exposing restored secrets, so its `RuntimeError` alone
did not establish a cause.

A subsequent read-only Restic metadata query selected the same latest snapshot
tagged `plan:pentagon-backup`, dated 2026-12-02 03:00:00 CET, with
`total_bytes_processed=680755289`. It confirmed the expected
`userdata/homelab` root, regular nonempty Vaultwarden SQLite and Backrest config
files, but no regular nonempty `data/cloudflared/config.yml` and zero
`data/cloudflared/*.json` credential files. An in-memory Backrest config check
confirmed that a repository password exists, without emitting its value.

The first required-file check therefore fails at Cloudflared configuration;
its later credential-file check would also lack an input. This is a recovery
requirement mismatch in the tested snapshot, not evidence that the SQLite/application
checks passed. No second restore or production restore was performed.

At this stage, whether the missing tunnel files were absent on the host, excluded by the current
backup plan, or stored at another source path remained unverified. A final
read-only source/exclusion query was interrupted before completion to bound the
investigation. The linked token-mode follow-up resolves that distinction without
changing backup configuration or creating a fresh snapshot.

Installation is established; successful isolated recovery is not yet established.
Raw recovery logs remain private. Generated knowledge snapshots have not been
refreshed. The recovery monitor remains enabled and reports the real failure.
