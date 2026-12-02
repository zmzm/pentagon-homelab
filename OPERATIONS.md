# 🛠 Operations

Operational commands and troubleshooting guide for the Pentagon homelab.

---

# Service inspection and deployment

Run from the repository root for an initial read-only inspection:

```bash
docker ps -a
docker stats --no-stream
systemctl --failed
sudo journalctl -u homelab-monitor.service --since today
```

For a specific container, use `docker logs --tail 100 CONTAINER_NAME`.
Core deployments and recovery prerequisites are documented in
[Ansible](ansible/README.md). The agent stack uses the
[Hermes deployment procedure](apps/hermes/README.md#configuration-and-deployment);
SmallTV uses its [app guide](apps/smalltv-dashboard/README.md#deployment).
Service restarts and updates require task authorization and component checks.

---

# Personal Agent Discovery and Diagnosis

The Hermes personal-agent stack runs from `apps/hermes`. Its current configuration is
Telegram-only, with a separate private approval bot; follow [the Telegram-only setup](apps/hermes/README.md#telegram-only-setup).
Retired transport cleanup is a separate [host stage](docs/matrix-retirement.md).
 Use read-only
`homelab_list_services` to discover configured tool coverage when a service
identifier is unknown or available coverage is needed. It reads gateway
`policy.services`, returning only identifiers and restart levels; it does not
query Docker or establish running state, health or reachability. Restart levels
are informational and do not bypass authorization or confirmation. A genuinely
ambiguous request still needs an actual user choice before inspection; never
substitute a configured service silently.

From `apps/hermes`, verify the deployed native tool selection and read-only MCP
path without sending a Telegram message or making a model request:

```bash
docker compose exec -T hermes python - < ../../scripts/verify_hermes_tool_registration.py
docker compose exec -T hermes python - < ../../scripts/verify_hermes_mcp.py
```

The first check verifies the configured personal MCP tools for CLI, Telegram and cron plus
the curated diagnosis skill. The second reads policy coverage and performs the
existing Vaultwarden inspection; it does not request a restart or approval.
See [API, authentication and targeted rollout steps](apps/hermes/README.md#service-discovery-and-rollout)
and [the verified deployment record](reports/2026-10-22-homelab-service-discovery.md).

Saved conversations can retain earlier instructions despite a Hermes restart.
Use a fresh user-controlled session when testing revised diagnosis behavior:
send standalone `!new`, choose **Approve Once** if prompted, and wait for its
confirmation. The operator must not confirm or send user events on the user's
behalf. This native session reset is separate from gateway restart approvals.

When an index refresh is explicitly authorized, refresh and check the allowlisted
homelab knowledge snapshot using [the documented host commands](apps/hermes/README.md#homelab-documentation).
Documentation-only refreshes need no service restart. Keep service policies,
credentials, monitoring and existing production schedules unchanged.

## FlowForge results in Telegram

Read `flowforge_get_run` or the retained approval status; never resubmit a run to
repair delivery. The relay delivers gateway-sanitized complete planning documents
and structured execution outcomes through its separate Telegram bot. Stop the
relay and archive state before manual recovery. Keep ambiguous sends and execution
claims intact. See [delivery](apps/hermes/README.md#planning-result-delivery).

# Ansible

The local inventory targets `pentagon`; `site.yml` is read-only preflight.
`prepare.yml` installs prerequisites and creates missing directories/networks.
All ten core Compose projects have dedicated deployment playbooks.
Managed configuration, encrypted Vault inputs and a separate SSH inventory for
replacement hosts are described in the [Ansible guide](ansible/README.md),
[managed configuration guide](ansible/MANAGED_CONFIGURATION.md) and
[remote provisioning guide](ansible/REMOTE_PROVISIONING.md).

Run from `ansible/` so the repository configuration is loaded. Follow the
component prerequisites before deploying; a successful preflight does not restore data.

---

# Secrets

Runtime environment files are local and ignored by Git. Tracked examples are:

- `apps/pihole-adapter/.env.example`
- `apps/portainer/.env.example`
- `apps/hermes/.env.example`

Private Ansible Vault files and restored runtime configuration are also required
for applicable services; see [managed configuration](ansible/MANAGED_CONFIGURATION.md).
Run Compose from the service directory so its local `.env` is loaded.

---

# Backup Recovery Verification

Backrest stores encrypted local snapshots of `/userdata/homelab`. Restore the latest
snapshot into private temporary storage and verify required files plus Vaultwarden
SQLite integrity with `sudo python3 -B scripts/verify-backup.py`. This never restores
into production. The USB copy remains incomplete and unverified.

Cloudflared now uses remotely managed token configuration. Recovery requires the
saved `apps/cloudflared/docker-compose.yml` and private `apps/cloudflared/.env`
with a nonempty literal `TUNNEL_TOKEN`; local `data/cloudflared/config.yml` and
named-tunnel JSON are not required in this mode. The verifier selects the mode
from the restored Compose file and retains the old file checks for locally
managed snapshots; host Python/PyYAML is required to read Compose. This offline
check verifies the saved token prerequisite,
not Cloudflare token acceptance or recovery of remote ingress/account settings.

## Expanded application recovery checks

`sudo python3 -B scripts/verify-backup.py --vaultwarden-app` starts a disposable
Vaultwarden using its installed image and restored data. It checks UI, synthetic
account login, encrypted item write/read/sync, original row counts and signing key.
The client image must first exist:

```bash
docker build -t homelab-recovery-client:v1 scripts/recovery-client
```

This independent image contains Python and cryptography. The verifier uses
`--pull never`, no external network, no published ports and no production data mount.
Synthetic writes affect only the temporary restored copy. No real user password is
needed. Real-user decryption, replacement-host provisioning and external recovery
remain separate acceptance checks. Dated [recovery reports](reports/) retain earlier evidence.

## Scheduled recovery verification

`homelab-recovery.timer` runs the Vaultwarden verifier every Sunday at 04:30
Europe/Warsaw with up to 30 minutes randomized delay and catch-up after downtime. Install through `ansible/scheduled-jobs.yml` after restoring the local Restic
repository, Backrest config, Caddy CA and Telegram monitoring credentials. The role
builds the recovery client if absent. It does not create a fresh backup.

The wrapper writes private status/logs under `/var/lib/homelab-recovery`, preserving
last success when a run fails or is interrupted. Monitoring checks failure, staleness
and stuck runs. A host-local lock prevents overlapping wrappers. Temporary restored
paths must be visible to Docker; they remain private. Forced termination can bypass
cleanup: inspect only identified `vaultwarden-restore-test-*` resources after checking
that no verifier is running.

```bash
sudo journalctl -u homelab-recovery.service --since today
systemctl list-timers homelab-recovery.timer
# Detailed restore output is private:
sudo less /var/lib/homelab-recovery/latest.log
```

# USB Backup Copy

**Current status:** USB copies failed both before and after approved filesystem repair and a move to USB 2. An explicitly authorized ext4 format attempt also stalled with repeated USB resets; formatting was not verified complete. The previous USB contents must be treated as erased; local safety copies remain in `data/usb-recovery/2026-10-11`. The device disconnected during writes, and the USB repository is incomplete and unverified. Do not rely on this drive for recovery. Use a different backup destination before retrying; see [the recovery report](reports/2026-10-11-backup-recovery.md#usb-copy-failure).

The PNY drive previously used exFAT UUID `E31C-6360`. The authorized format attempt invalidates that identity; the USB helper still contains the old UUID and must be updated only after a usable replacement filesystem is confirmed. The intended encrypted repository path is `homelab-backups/restic`. The copy uses the same password as Backrest repository `home-lab`; keep that password somewhere secure outside this server.

With the USB drive mounted, run from the repository root:

```bash
sudo python3 scripts/backup_usb.py
```

This copies snapshots from the local repository and skips snapshots already present. It identifies the mounted drive by UUID, refuses to copy if the expected drive is absent, and never prunes snapshots. Future copies are manual; no USB schedule is installed.

For a full USB integrity check after copying:

```bash
sudo python3 scripts/backup_usb.py --verify
```

Test recovery directly from the USB copy:

```bash
sudo env PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify-backup.py --usb
```

The initial repository creation uses `--initialize`; it is unnecessary for normal copies. USB repository contents are encrypted, including restored application secrets. Safely eject the drive before unplugging it. This is a separate storage device in the same location; an off-site copy remains future work.

---

# Read-only troubleshooting

```bash
# Container, network and disk status
docker network ls
docker system df
df -h
ss -tulnp

# DNS through the local recursive resolver
dig example.com @127.0.0.1 -p 5335
dig vault.home.arpa

# Host logs
journalctl -u docker --since today
```

For TLS endpoint checks, use the restored Caddy CA as described in the component's
Ansible guide. A running container alone does not prove application recovery or
external reachability. Record incidents with [the incident template](INCIDENT_TEMPLATE.md).

---

# System Monitoring

Automated checks run every five minutes through `homelab-monitor.timer`. Disk warnings start at 85% used; critical alerts start at 95% used or less than 2 GiB free. Repository configuration also checks Vaultwarden/Backrest HTTPS, Pi-hole local records and Unbound A resolution. Container health `starting` has 180 seconds of grace; it does not establish recovery. Alerts go to the configured private Telegram chat and local journal. Telegram includes allowlisted names, fixed reasons and next steps, while omitting free-text diagnostics; inspect the journal or run the read-only check below for details. See [monitoring rollout and evidence limits](monitoring/README.md#configuration-compatibility-and-rollout) before applying repository changes. The private credential file is `data/monitoring/telegram.env` (root-owned, mode 0600). Failed or ambiguous sends follow the bounded retry/review rules in the monitoring guide.
```bash
sudo journalctl -u homelab-monitor.service --since today
systemctl list-timers homelab-monitor.timer
sudo python3 -B scripts/monitor.py --check
```

Use `/status` or `!status` in the monitoring bot private chat for a fresh report, including RAM. The Menu button lists `/status`; its separate timer polls every 15 seconds. See [monitoring setup](monitoring/README.md) for configuration, installation, and coverage limits. Use `btop` and `df -h` for manual resource checks.

# Ansible Host Preparation

Run from `ansible/` to load the repository configuration:

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook site.yml
ansible-playbook prepare.yml --check --diff
ansible-playbook prepare.yml
```

`site.yml` is read-only. `prepare.yml` uses sudo to install missing prerequisites, ensure Docker is running/enabled, and create missing directories/networks. It preserves existing directory permissions and network connections. It does not run Compose deployments or render secrets. See [Ansible usage and rebuild prerequisites](ansible/README.md).


## Core service deployment with Ansible

From `ansible/`:

```bash
ansible-playbook backrest.yml --check --diff
ansible-playbook backrest.yml
```

This deploys only the Backrest Compose project. Review its [deployment prerequisites](ansible/README.md) before applying it. Homepage was intentionally retired on 2026-12-02 and is no longer monitored; do not run the retained `homepage.yml` as part of normal recovery. Its legacy Caddy/DNS/widget configuration is pending coordinated cleanup.

Equivalent dedicated playbooks exist for all ten core Compose projects; see
[component prerequisites and checks](ansible/README.md). Hermes and SmallTV retain
their separate deployment procedures linked above.
