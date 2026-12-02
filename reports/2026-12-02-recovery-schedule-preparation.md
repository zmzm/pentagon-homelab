# Recovery schedule preparation — 2026-12-02

Preparation for the priority [monitoring follow-up](../monitoring/README.md#follow-up-sessions).
The initial preparation below is retained as historical evidence. The owner later
authorized installation and the first isolated restore verification; see the
[live rollout report](2026-12-02-recovery-schedule-rollout.md).

## Observed evidence

- Host `systemctl --no-pager status homelab-recovery.timer` and `.service`
  both returned exit 4, unit not found; confirmed outside the sandbox.
- The sandbox metadata probe found neither `/var/lib/homelab-recovery` nor
  `status.json`. Privileged host verification of that path remains pending.
- `ansible-playbook scheduled-jobs.yml --syntax-check` passed.
- `ansible-playbook scheduled-jobs.yml --check` initially failed the systemd
  assertion inside the sandbox. The approved repeat outside the sandbox passed
  that assertion, then stopped at prerequisite metadata inspection because
  `sudo` requires a password. Recap: `ok=7 changed=0 failed=1 skipped=4`.
  This is an incomplete preview, not a passed prerequisite check.
- Docker, curl, dig, Restic, Ansible and Python are available; importing PyYAML
  succeeded. Docker socket access and private Restic/Backrest/CA/Telegram path
  inspection were denied to the unprivileged process; these remain unverified.
- The sandbox reported 8,038,055,936 bytes free in `/tmp` and 13,622 MiB
  available memory. Recheck host storage before a real run; the latest snapshot
  size was inaccessible, so storage sufficiency is not established.

No units were installed, restore started, Telegram event sent, monitoring check
disabled or success status manufactured. No recovery implementation changed.

## Concrete continuation

1. Complete the read-only preview interactively on the host:

   ```bash
   cd /home/pentagon-admin/Projects/pentagon-homelab/ansible
   ansible-playbook scheduled-jobs.yml --check --ask-become-pass
   ```

   Review restored prerequisites, existing client image and Vaultwarden, then
   inspect latest eligible Restic snapshot size without exposing credentials.
   Do not send the become password through chat.

2. Separately authorize the host application stage:

   ```bash
   ansible-playbook scheduled-jobs.yml --ask-become-pass
   ```

   This is the existing supported installer, not a recovery-only change. It
   imports the host preflight, reconciles monitoring/Telegram-status/recovery
   scripts, configuration and units, enables timers, and configures the private
   Telegram bot menu in live mode. It can build `homelab-recovery-client:v1`
   if missing, fetching external dependencies. Review the completed preview
   before approval. Enabling the persistent recovery timer can trigger catch-up;
   installation authorization must account for that possibility rather than
   assume the first restore waits until Sunday.

3. Before enabling the timer or authorizing an initial run, agree the resource
   budget: service timeout 30 minutes plus 3 minutes stop grace; temporary free
   space at least latest snapshot processed bytes plus 512 MiB. The two test
   containers have combined limits of 768 MiB RAM and 2 CPU; the host Restic and
   Python processes have no corresponding aggregate memory/CPU cap. Inspect
   available host resources and image-build requirements before proceeding.

4. With restore authorization, use the installed wrapper via
   `sudo systemctl start homelab-recovery.service`, after checking for an
   already-running catch-up invocation. Do not start a duplicate test. The test
   restores into private temporary storage, uses installed images with
   `--pull never`, no external container network, no published ports and no
   production data mount. Synthetic writes affect the restored copy.

## Acceptance still required

Confirm the timer is enabled and scheduled for Sunday 04:30 Europe/Warsaw plus
up to 30 minutes randomized delay. Observe a real isolated run completing with
exit 0 and valid private status `success` with fresh `last_success_at`. Keep logs
private. Installed units or successful syntax checks alone do not satisfy this.

Sources: [Ansible installation](../ansible/README.md#monitoring-and-recovery-jobs),
[operations](../OPERATIONS.md#scheduled-recovery-verification),
[service](../monitoring/homelab-recovery.service),
[timer](../monitoring/homelab-recovery.timer), and
[role](../ansible/roles/scheduled_jobs/tasks/main.yml).
The separate homelab Knowledge Router corpus was queried using the current
snapshot and an external temporary cache; it returned historical incident
material, which was not used as evidence of current runtime state. No generated
repository snapshot was edited or refreshed.
