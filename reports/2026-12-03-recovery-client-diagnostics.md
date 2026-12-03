# Vaultwarden recovery client diagnostics — 2026-12-03

Follow-up to the [remaining application-test failure](2026-12-02-cloudflared-recovery-mode.md#validation-and-remaining-acceptance).

## Implementation and compatibility

The synthetic client previously let Python emit an exception traceback into
captured stderr. The application verifier did not retain it, and the recovery
wrapper intentionally stored only the exception class to avoid exposing restored
secrets. The exact failing application operation therefore remained unknown.

The client now emits a small failure record containing a fixed stage, an error
category and, for HTTP errors, the numeric status. It never includes exception
text, URLs, response bodies, account identifiers, passwords, keys or tokens.
The parent accepts only a bounded, allowlisted record and prints its safe fields
into the existing private recovery log. Unknown/malformed output is discarded;
a client timeout receives a separate fixed message. Client failures still raise
through the verifier, so they cannot publish recovery success.

The producer is `vaultwarden_recovery_client.py`, piped into the existing client
image at runtime; `verify_vaultwarden_app.py` is its only protocol consumer.
No image build is required. Recovery status fields, previous success records,
monitoring/Telegram readers, isolation checks, restored-data scope, resource
limits and cleanup remain unchanged. No raw stderr or new diagnostic field is
persisted in `status.json`.

## Validation and operational evidence

Offline validation passed: four safe-diagnostic tests, six recovery publication/
bundle tests, six Cloudflared prerequisite tests, and `git diff --check`.
The diagnostic tests cover refusal of a non-isolated interface set, a registration
HTTP error, suppression of arbitrary exception text and rejection of malformed,
oversized or non-allowlisted child output. They use synthetic inputs with mocked
HTTP, no Docker, real restore, Telegram events or production writes.

Read-only host systemd inspection confirmed the installed service runs
`/usr/bin/python3 -B /home/pentagon-admin/Projects/pentagon-homelab/scripts/recovery_test.py`
directly from this checkout. It was still failed from the December 2 invocation;
the next scheduled run was December 6 at 04:54:52 CET. Publishing the scripts into
this checkout makes them available to the next invocation without a service
restart. Preparation and tests were performed in a separate worktree first.

A privileged preflight was attempted to read eligible snapshot metadata, check
free space and verify existing images before a new isolated run. It stopped at
`sudo: a password is required`; none of those privileged checks or a restore
ran. There was no automatic password/sudo fallback. The client failure's exact
stage and cause remain unverified, and successful recovery acceptance remains
open. No monitoring check was disabled or result fabricated.

## Host continuation

After reviewing the patch, complete the resource/snapshot checks documented in
[preparation](2026-12-02-recovery-schedule-preparation.md#concrete-continuation).
Check the service is not already active, then run the installed wrapper once:

```bash
systemctl show homelab-recovery.service -p ActiveState -p SubState
sudo systemctl start homelab-recovery.service
```

A failed test is expected to leave the service failed and retain its private log.
Read only the fixed application-test messages when sharing diagnostics:

```bash
sudo grep -E '^(PASS:|FAIL:|Temporary Vaultwarden container removed\.)' /var/lib/homelab-recovery/latest.log
```

Do not share the full log or restored files. Diagnose the reported stage before
rerunning; do not loop restore attempts. Acceptance still requires a genuine
isolated application run with exit 0 and valid fresh success status. No generated
knowledge snapshot was refreshed.

## Follow-up after the owner's host run

The owner ran the installed service and provided its filtered application output:
file/SQLite verification passed, then the client reported `diagnostic unavailable`,
and the temporary Vaultwarden container was removed. Read-only systemd inspection
confirmed the December 3 invocation ran 15:14:46–15:14:52 CET and exited 1. This
still does not identify an application HTTP failure: the error could precede
`main()` or originate from the Docker command, or a valid diagnostic could have
been surrounded by warning output.

The follow-up moves third-party imports inside the safe diagnostic boundary and
adds a fixed startup marker. The parent now reports the container command's exit
code and whether that marker arrived; it validates diagnostic records from a
bounded stderr tail while discarding warning/traceback text. Successful client
runs must contain the expected fixed completion marker. Status publication and
monitoring semantics remain unchanged.

A standalone preflight runs the same piped client in a disposable network-disabled
container with the existing 256 MiB/1 CPU limits. It checks dependency imports and
the loopback-only network, then exits before HTTP, key generation or account
creation. It mounts no host data, restores no snapshot, changes no recovery status,
contacts no production service and fetches no image. It also does not test the
shared network namespace of the full application test or application recovery.

```bash
sudo python3 -B /home/pentagon-admin/Projects/pentagon-homelab/scripts/verify_vaultwarden_app.py --client-preflight
```

Run this preflight before another restore attempt and share its fixed PASS/FAIL
output. If it passes, the cause of the earlier failure is still unverified; use
the improved full-test diagnostics for a subsequent explicitly chosen isolated
application run, rather than automatically looping restores.

Follow-up offline validation passed: ten client/preflight tests, six recovery
publication/bundle tests, six Cloudflared prerequisite tests, and `git diff --check`.
The added tests execute the actual stdin script with an injected import failure,
exercise warning-prefixed records and Docker launch errors, verify preflight
avoids HTTP/account work and host mounts, and reject a zero exit without completion.
The agent's host Docker metadata inspection was denied by OS socket permissions;
no live preflight or new restore ran from this session.
