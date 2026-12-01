# Matrix retirement: repository validation, 2026-12-01–02

Implemented in the repository; **not deployed or live accepted**. The separate
[host application plan](../docs/matrix-retirement.md) contains inventory, archive,
quiescence, exact retirement targets, acceptance and final deletion gates.

## Baseline and authority

- Initial HEAD: `55def19` (`chore(flowforge): pass DeepSeek credentials to planner and executor`).
- Initial `git status --porcelain=v1` was empty. Existing migration implementation
  was already in tracked history; no dirty migration/unrelated edits were reverted
  or absorbed. Private ignored runtime files were not edited.
- Read root and gateway AGENTS.md, gateway development rules and engineering
  guidance for authorization, state/recovery, contracts, restart verification,
  delivery, checks and rollout.
- Resolved coding root from the documented Compose default:
  `/home/pentagon-admin/Projects/obsidian-vaults/coding`; read applicable AGENTS,
  RULES, common/engineering/SKILL.md and its state, retries, contracts, boundaries,
  verification and observability references. No vault modifications/fetches.
- Consulted the existing homelab corpus using the configured Knowledge Router
  launcher with explicit snapshot vault and a separate writable `/tmp` cache.
  Source/configuration and tests established the desired repository changes;
  historical retrieval did not establish runtime health.

## Dependencies and disposition

| Area | Finding and change |
| --- | --- |
| Gateway common logic | Telegram inherited `ApprovalRelay` from `matrix-approvals.mjs` and shared formatting from `matrix-approval-messages.mjs`; extracted to neutral `approval-relay.mjs` and `approval-messages.mjs` |
| Agent transport | Removed Matrix relay, event parser, media upload/send implementation, Matrix-only presentation exports and transport tests; retained neutral HTTP client, removed its Matrix media-path exception |
| Tests and compatibility | Restart integration now delivers through Telegram; retained stored-action/session binding, claim-before-dispatch and uncertain delivery regressions. Historical gateway evidence fields/tests remain |
| Compose/env | Current Hermes Compose already selected Telegram only. Removed independent `apps/matrix` Compose/env example. Private `.env` and runtime policy remain host-stage targets |
| Ansible | Removed Matrix role, deployment/config playbooks, Vault importer/template/test; removed app/data entries. Shared config/tunnel, service-secret importer and scheduled_jobs roles no longer require Synapse/Postgres |
| Backup/recovery | Removed Matrix dump/status scripts/tests and four units. General Restic/USB/staging/recovery remain. Vaultwarden verifier now owns its command helper and uses a separate Python/cryptography client image instead of Synapse |
| Monitoring | Removed two containers, loopback-8008 health, dump check, credentials/settings and Matrix delivery code. Telegram alerts/status, journal, Backrest and weekly recovery remain; old local queue records stay inert pending archive |
| SmallTV | Removed retired dump prerequisite from exporter/pages/alert names; backup job and recovery remain, using existing summary schema with tolerated extra old keys |
| Routes | Removed Matrix desired ingress and health/selection prerequisites from shared Cloudflared Ansible. Retained external `vladjik.dev` origin, connector, credentials and other shared resources. Caddy has no tracked Matrix route |
| Saved work | No state reset, old-action execution, claim transfer or schedule creation. Native saved jobs unavailable pending authorized OS access; see inventory gap below |
| Documentation | Updated current architecture/services/domains/operations, recovery, Hermes/gateway/monitoring/Ansible/SmallTV and engineering instructions. Dated reports/incidents preserved; old action/migration plans explicitly marked historical |

Logical commits:

1. `a55b7c5` — neutral approval reconciliation/messages, with original transport retained for extraction checks.
2. `1303a4c` — transport deletion and Telegram restart reporting.
3. `3f11fdb` — infrastructure/monitoring/recovery cleanup.
4. Documentation, current retrieval fixtures, final formatting and this validation record.

No approval/audit/run schema was removed or rewritten. Existing consumers keep
historical decision fields. Shared-resource consumers were checked before changes;
the dependency on Synapse's Python image was replaced rather than deleting the
Vaultwarden recovery capability. The new image needs a later build/import/recovery
acceptance; source and modeled checks do not prove that runtime path.

## Read-only retained-state observations

Only counts/statuses were emitted; no tokens, prompts, plan text or audit content:

- Gateway: 12 DONE, 1 FAILED approval records; no PENDING/APPROVED/CONSUMED records
  in the inspected directory. Audit size: 2,179,769 bytes, retained untouched; all 6,168 JSONL rows parse.
  No inspected audit row had top-level legacy Matrix evidence fields; their
  compatibility is covered by retained gateway fixtures, not a live legacy sample.
- Telegram relay version 1: 13 prompts, all finished; 0 workflowPending;
  13 executionAttempted claims; 36 deliveries, all sent.
- No local `data/matrix-approvals` directory existed at inspection.
- **Unavailable:** `data/hermes` returned OS permission denied, so cron jobs,
  native work and old-platform state were not inspected/migrated. No sudo or
  alternate access path was attempted. This is not evidence that no saved Matrix
  jobs exist. Private host/systemd/tunnel state was not inventoried as live state.

These observations are point-in-time file evidence, not transactionally coherent
runtime acceptance or a host-wide claim. The host plan requires repeating inventory
under authorized access and completing an exact job-ID disposition table before
scheduler activation or data deletion. Legacy delivery claims must be archived
separately, never imported into active Telegram state.

## Checks actually run

| Check | Result and limit |
| --- | --- |
| Gateway extraction `npm run check` | Passed, 186 tests, 0 skipped before transport deletion |
| Gateway after removal / final `npm run check` | Passed, 143 tests, 0 skipped; ESLint, Prettier, fake Docker/Telegram and local HTTP/Unix/storage fixtures |
| `python3 -m unittest discover -s scripts -p 'test_*.py'` | Passed, 84 tests; includes monitor/Telegram/status, recovery publication, configuration, Compose and runtime-policy fixtures |
| Monitor/Telegram focused checks | Passed, 41 tests; Telegram status separately passed 11; these are included in the 84-test total |
| SmallTV `test_*.py` | Passed, 30 tests |
| Ansible `tests/test_*.py` | Passed, 13 tests; target/import/staging guards, no host deployment |
| Ansible syntax | Passed for scheduled-jobs.yml, cloudflared.yml and cloudflared-config.yml from ansible/ |
| Remaining systemd units | `systemd-analyze verify` passed for monitor, Telegram-status and recovery service/timer pairs; no services started |
| Hermes `docker compose config --quiet` | Passed against existing private interpolation; no expanded values printed; no up/build/restart |
| FlowForge inspector | Passed, 6 tests, including its local HTTP fixture; no production requests |
| Skill checker | Passed, 8 tests (included in scripts total); no model calls/native-session reset |
| Local links / `git diff --check` | Changed current Markdown file targets exist; whitespace check passed |
| Existing knowledge snapshot `--check` | Expected not-ready, `sourceChanged:true`; pointer remains `9f8b4d80fb80d91b8d11db82b23b5f8214be6a36dc0a43eaa58d23ca5fbaf17b` |

Sandbox blocked local sockets/subprocesses and systemd SO_PASSCRED; affected checks
were rerun successfully outside it with approval. Git writes likewise required
approval because sandbox .git was read-only. This did not authorize production
service changes. An outdated pre-existing Compose test expected DeepSeek credentials
only in Hermes despite baseline `55def19` passing them to FlowForge; expectations
now match those model consumers. An initially changed non-Telegram test fixture was
corrected to use CLI. Final checks above are the corrected outcomes.

The real Knowledge Router test now asks about public Cloudflare access, **weekly
Backrest backup verification**, and the historical DNS incident. It passed against
temporary test projections with exact original citations and source-kind checks.
Generic recovery queries can route to the historical data-loss incident; the explicit
Backrest target disambiguates the operational question. No router algorithm or source
allowlist was changed. Temporary fixture indexes are separate from active data.

The active homelab snapshot was neither edited manually nor rebuilt. Allowlisted
README/architecture/services/domains/operations/recovery/monitoring/Hermes documents
changed, so authorized refresh/check is needed after final commit.

## Remaining mentions and limits

The final tracked-source search found no retired transport import, enabled desired
Matrix service/job, environment requirement or loopback-8008 health prerequisite.
Remaining matches are intentional:

- historical gateway decision fields and reader/audit tests;
- fixtures proving old notification credentials do not enter inspector subprocesses,
  secret files stay excluded from recovery bundles and active Compose lacks Matrix;
- inert old monitor pending-queue preservation tests;
- dated reports/incidents/deployment observations and explicitly historical plans;
- retirement/archive instructions and references, including old paths/unit names;
- the unrelated English term “verification matrix.”

No live Telegram message, approval/rejection, schedule, monitoring notification,
workflow result, paid call, state migration, service restart, image build, route/DNS
change, data removal or credential revocation was performed for this retirement.
No old action or media upload was replayed. Full readiness on the host remains
conditional on job/claim inventory, verified independent archive, scoped deployment
and the acceptance checklist in the host plan.

## Execution ownership

One Explorer agent (`gpt-6-luna`, read-only, no recursive delegation) inventoried
repository dependencies and shared guidance. The primary agent owned decisions,
all changes, state-count inspection, validation, commits and the host plan. Critical
consumers were checked directly before edits; extra recovery/SmallTV and retrieval
investigation was needed because the original inventory did not enumerate those
indirect dependencies and the final retrieval check exposed ambiguous routing.
