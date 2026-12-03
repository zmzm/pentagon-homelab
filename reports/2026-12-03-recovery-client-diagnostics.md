# Vaultwarden recovery client diagnostics — 2026-12-03

Update: the owner’s subsequent isolated run passed; see [successful live acceptance](#successful-live-acceptance). Earlier open/failure statements below describe the investigation stages.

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

## Registration API mismatch identified

The owner reported a successful standalone preflight, followed by one full test
with `exit_code=1 client_started=yes stage=register kind=http http_status=404`.
The restore/file/SQLite checks passed again and the temporary server was removed.
This localizes the failure to the registration request, rather than dependency
imports or starting the client. The reported failure is not successful recovery.

The client used `POST /identity/accounts/register`. Upstream explicitly removed
that legacy route in [Vaultwarden PR #7809](https://github.com/dani-garcia/vaultwarden/pull/7809)
on October 4, 2026. The current [identity API source](https://github.com/dani-garcia/vaultwarden/blob/main/src/api/identity.rs)
exposes the token request and `register/finish`; when verification is disabled,
the token is returned directly, as JSON when requested or as plain text.
The [account API source](https://github.com/dani-garcia/vaultwarden/blob/main/src/api/core/accounts.rs)
requires the verification token and account key pair for this registration flow.
Sources were inspected December 3. Compose uses a mutable `latest` tag; the exact
installed version was not retrieved because host Docker access remains denied.
The observed 404 agrees with the upstream removal; version identity is unverified.

The synthetic client now requests the token with `Accept: application/json`,
validates a nonempty bounded token (accepting the older plain-text response too),
and submits it once to `/identity/accounts/register/finish`. It generates a
synthetic RSA-2048 account key pair, sends the DER public key and the private key
encrypted under its synthetic vault key. Diagnostic stages distinguish account
key generation, token retrieval and finishing registration. No legacy fallback,
automatic write retry, real account login, external mail or production mount was
added. The restored server's existing disabled-verification setting is retained.

Compatibility: the client talks to the disposable server created from the running
production image. Only the private client-to-server registration protocol and
its parent diagnostic-stage allowlist change. Recovery status records and their
monitoring/Telegram readers are unchanged; no migration or image rebuild is needed.
The scripts are published into the checkout used by the installed wrapper.

Validation passed: 13 client/preflight tests, six recovery publication/bundle
tests, six Cloudflared prerequisite tests, and `git diff --check`. New cases model
the documented registration contract with both token response formats and execute
real client cryptography through login and encrypted-item write/read/decrypt/sync.
Invalid tokens stop before account creation; a failed registration is not replayed
or followed by login. These mocked HTTP tests do not establish live application
recovery. One new isolated wrapper run is still required for acceptance, followed
by verification of its actual exit code and fresh success status. Do not mark the
monitoring check successful manually. No new restore was run by the agent.

## Vaultwarden 1.37.5 cipher ownership field

After the registration correction, the owner reported `stage=create kind=http
http_status=422`; the restore/file/SQLite checks passed and the temporary server
was removed. Since the client reached `create`, registration, login and the
synthetic-account profile check completed. The owner then supplied the installed
versions: Vaultwarden 1.37.5 and Web-Vault 2026.10.1.

The [1.37.5 cipher API source](https://github.com/dani-garcia/vaultwarden/blob/1.37.5/src/api/core/ciphers.rs#L239-L297)
defines `encryptedFor` as a required user ID; its POST handler also requires it to
match the authenticated user. The client omitted this field. The current upstream
main branch makes it optional, so reviewing main alone did not reveal the mismatch.
The tagged source establishes a concrete request-contract defect consistent with
the observed 422; successful correction still requires live acceptance.

The client now retains the synthetic account's profile, validates its ID as a
UUID and supplies it as `encryptedFor`. It does not derive ownership from a real
user or a restored account. No status schema, retained records, monitor/Telegram
consumers, image or deployment configuration changes are required. The installed
wrapper receives the script update through its existing checkout path.

Validation passed: 15 client/preflight tests, six recovery publication/bundle
tests, six Cloudflared prerequisite tests, and `git diff --check`. The HTTP fixture
now enforces 1.37.5's ownership field during the encrypted-item round trip; new
cases verify that an invalid profile UUID stops before the write and that a
cipher HTTP 422 neither retries nor reports success. These checks use mocked
HTTP and real synthetic cryptography, with no Docker or restore. Live recovery
remains unaccepted; retain the real failed status until a new isolated run passes
and its private status records a fresh `last_success_at`.


## Successful live acceptance

The owner ran `sudo systemctl start homelab-recovery.service`; it returned without
an error message. The supplied filtered private log showed all three success
markers: restored files and SQLite integrity; recovered UI, disposable-account
login and encrypted-item write/read/sync; preserved schema, original row counts
and signing key with synthetic data confined to the disposable copy. It also
confirmed removal of the temporary Vaultwarden container.

The owner supplied the wrapper's actual private `status.json`:

```json
{"status":"success","started_at":1796314832.4982708,"last_success_at":1796314839.7277625,"completed_at":1796314839.7277625}
```

This records a run on December 3, 2026, 17:20:32.498–17:20:39.728 CET, lasting
approximately 7.229 seconds. `last_success_at` equals this run's completion time;
it is not a retained earlier success. Together with the application success
markers, this satisfies the outstanding isolated application recovery acceptance.
Evidence is the owner's host command output, not an agent-observed rerun. The
status was produced by the wrapper; no result was manufactured or monitoring
check disabled.

The first recovery follow-up item is closed for this observed run. Scheduled
future runs and the existing recovery monitor remain responsible for detecting
regressions. A later normal monitoring result/Telegram status was not supplied
and is not claimed here. This local restored-copy test does not establish
replacement-host recovery, off-host backup recovery or external ingress recovery.
No further restore, restart, Telegram event or knowledge snapshot refresh was
performed for this acceptance documentation. Documentation validation:
`git diff --check` passed; application tests were not repeated for this prose-only
update (the preceding implementation validation remains recorded above).
