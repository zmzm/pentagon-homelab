# Hermes command access and optional DeepSeek preparation

## Changes and compatibility

- Added Telegram `/usage`, `/context` and `/title` to the regular-user allowlist.
- Added restricted `/model glm`, `/model deepseek` (Flash) and
  `/model deepseek-pro` choices. The runtime guard validates named choices and
  supplies explicit native `--provider` and `--session` arguments. It rejects
  arbitrary arguments, global/runtime/reasoning changes and native pickers.
- A task-local guard permits commits only during a validated command from the
  same private Telegram sender/chat, with no global, one-turn or reasoning scope.
- Kept the reserved non-user admin ID and empty group grants. No admin access
  was granted, and `/agents` and `/resume` remain excluded.
- Added an optional DeepSeek environment key only to the Hermes service, with
  a fixed provider endpoint. The private `.env` has an empty key placeholder;
  no real key was supplied or committed. The initial `zai` / `glm-5.3` default
  and its endpoint remain unchanged.

Affected consumers are Hermes's native gateway command handler, session model
override store and environment-based provider resolver. The gateway MCP bridge,
broker, FlowForge services and approval relay do not receive the new credential
or change contracts. No retained-state migration is required. The switch uses
native session overrides; rollback does not erase existing overrides or records.
The guard is version dependent and rejects startup on an incompatible handler
signature; rerun the installed-image checks before any image update.

## Verification

The image actually inspected and used in disposable offline validation reported
**Hermes Agent v0.23.5 (2026.9.24), upstream a428f534**. Earlier repository reports
describe a different image; they were not used as proof of current compatibility.
Installed model-handler source was read to verify the parser, persistence flags,
event API and commit callback boundary.

Passed:

- `python3 -m unittest discover -s scripts -p 'test_hermes_*.py'`: 16 tests,
  including optional-key Compose rendering, credential isolation, restricted
  model choices, commit restrictions and missing-key handling.
- `python3 -m unittest discover -s scripts -p test_verify_hermes_skills.py`:
  8 verifier regressions.
- `docker compose config --quiet` from `apps/hermes`.
- `python3 scripts/verify_hermes_skills.py --evidence /tmp/hermes-deepseek-final-evidence.json`:
  native startup/imports, 19 Telegram tests, CLI/Telegram/cron tool inventory,
  curated skill loading and validation-only HTTP guard checks. Real native
  parsing confirms all three choices have explicit session scope; the test
  intercepts before model resolution, so no provider request is sent.
- `git diff --check`.

The verifier confirmed production containers and its production skill/memory
snapshot were unchanged. Its initial default evidence destination was unwritable
due to OS permissions after the checks ran; an output-path option was added and
the verifier completed successfully with a new private `/tmp` evidence file.
Verification was repeated after tightening the final model commit boundary.

## Deployment and limits

Not deployed. No production restart, Telegram message, session reset or paid
model call was performed. DeepSeek authentication, actual provider responses
and a complete live model switch remain unverified. Tests prove the modeled
policy and installed parser integration, not a live session's provider response.

Fill `DEEPSEEK_API_KEY` privately in `apps/hermes/.env`, then follow the documented
Hermes-only rollout with active work checked before recreation. A fresh process
is required to load the environment key and command guard. Keep native state;
do not recreate other services or delete sessions. User-controlled session
switching and `/usage`, `/context`, `/title` are subsequent live acceptance.
