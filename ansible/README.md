# Ansible host preparation

`site.yml` remains the read-only preflight. `prepare.yml` runs that preflight, then installs missing prerequisites, ensures Docker is running/enabled, creates missing base directories, and creates missing shared Docker networks. It does not deploy Compose applications or render secrets.

Run commands from this directory so Ansible loads `ansible.cfg` and the local inventory:

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook site.yml
ansible-playbook prepare.yml --syntax-check
ansible-playbook prepare.yml --check --diff
ansible-playbook prepare.yml
# Repeat: an already prepared host should report changed=0.
ansible-playbook prepare.yml
```

Preparation uses privilege escalation (`become: true`). Add `-K` if sudo requires a password. The current inventory targets only the local `pentagon` host.

For a future replacement machine, use the separate [SSH inventory and remote preparation guide](REMOTE_PROVISIONING.md). `inventory.ssh.example.yml` is a placeholder template; the private `inventory.ssh.yml` is ignored by Git. `remote-preflight.yml` verifies an explicit target without provisioning it. The shared preflight automatically verifies identity for hosts in `homelab_replacement` before the existing playbooks proceed; local inventory behavior is preserved.

The host needs Python 3, Ansible, and the `community.docker` collection. The tested baseline is Ansible core 2.19.4 and community.docker 4.7.0. For a controller without that collection:

```bash
ansible-galaxy collection install -r requirements.yml
```

The prerequisite role configures a missing official Docker apt repository on Debian 12/13 and Ubuntu 22.04/24.04/26.04 LTS, for ARM64/AMD64. It preserves a matching existing legacy `.list` or Deb822 `.sources` entry and its signing-key file. Duplicate, mismatched, disabled/conflicting destination or signature-bypassing entries stop preparation; unsupported distributions/architectures require separate review. Existing distribution Docker/runtime packages and unmanaged Docker binaries are rejected rather than removed automatically.

Validation on 2026-10-21: production preview, deployment, repeat and final preview passed with `changed=0`, `failed=0`. Existing Docker package versions, daemon PID, managed container IDs and repository/key files were preserved. Temporary Debian ARM64 and Ubuntu AMD64 apt roots verified repository creation, key fingerprint checks, signed metadata and package candidates; no packages were installed in these fixtures. All 15 regression tests and all 18 production health checks passed. A full fresh-host installation remains untested. See [the bootstrap report](../reports/2026-10-21-docker-bootstrap.md).

Missing HTTPS/GPG tools are installed first. A new Docker key is downloaded over verified HTTPS, checked against the expected primary fingerprint, and referenced by a dedicated `Signed-By` source. Repository metadata is refreshed when adding a source or installing missing prerequisites. Existing requested package versions are pinned for that run, including Docker Engine/CLI, containerd and Buildx/Compose plugins; missing packages use the current stable candidate. This is not a permanent cross-host version lock. Docker is ensured running/enabled without changing daemon settings. No convenience installation script is used. This automates package/repository preparation, not OS installation or a complete bare-metal rebuild. Sources: [Docker Debian installation](https://docs.docker.com/engine/install/debian/) and [Ubuntu installation](https://docs.docker.com/engine/install/ubuntu/).

`group_vars/homelab.yml` declares package names, paths, the account used for new directories, and shared networks. Change those values before using another account or repository location. The repository and owning account must already exist.

Existing data directory ownership and modes are preserved. Missing directories are created with declared ownership and modes; no recursive changes are made. Existing files/symlinks in directory paths fail validation. Service-specific subdirectories and UID/GID requirements still need documenting before full deployment. Retired TURN and Netdata paths are absent.

Existing shared networks are inspected and must use the bridge driver. They are left intact, including subnet, labels, options, and container connections. Only missing networks are created. Network recreation and IPAM changes require a separate reviewed change.

You can target individual roles after the preflight:

```bash
ansible-playbook prepare.yml --tags directories --check --diff
ansible-playbook prepare.yml --tags networks --check --diff
```

The preflight is tagged `always` so these commands still validate the repository. Tool verification commands run in check mode because they are read-only. For a missing repository, preview reports the planned setup without downloading keys or updating apt metadata. Package installation/daemon checks that require Docker are deferred when it is absent; a preview is not proof of installable packages on a fresh host. Bootstrap with `--tags prerequisites`, then preview directories/networks separately, as described in [remote preparation](REMOTE_PROVISIONING.md).

All ten Compose projects have dedicated deployment playbooks: Caddy, Pi-hole, Homepage, Portainer, Watchtower, Vaultwarden, Backrest, Unbound, the Pi-hole adapter, and Cloudflare Tunnel. Portainer also supports rendering its environment file from Vault variables. Monitoring and recovery units are managed by `scheduled-jobs.yml`. Full rebuild testing, further Vault rendering, and remote provisioning remain separate work.

Validation on 2026-10-11: syntax validation passed; the production preview and two live runs reported `changed=0`, `failed=0`. An isolated temporary directory and unused bridge network were predicted and created (`changed=2`), then a repeat reported `changed=0`. The new directory was verified root-owned with mode 0700. Both temporary resources were removed. Production monitoring remained healthy across all 17 checks.

## Caddy deployment

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook caddy.yml --syntax-check
ansible-playbook caddy.yml --check --diff
ansible-playbook caddy.yml
```

Run `prepare.yml` and restore the complete `data/caddy/data` and `data/caddy/config` directories first. The role requires the existing local CA's `root.crt`, `root.key`, `intermediate.crt`, and `intermediate.key`; missing files stop deployment. The directories' current ownership is `pentagon-admin:pentagon-admin`, mode 0775. Root CA files are owned by the same account, mode 0600; intermediate files are root-owned, mode 0600. The role preserves these contents, owners and modes. The current Caddy image runs as root. CA keys remain restored runtime secrets; they are not generated or templated by this role.

Compose now treats `proxy` as an external network, matching the existing Ansible network-preparation role. Caddy requires that bridge network to exist and does not recreate it. The role verifies all three bind mounts against inventory, including the read-only Caddyfile, then validates configuration in a disposable container using read-only `/data` and `/config` mounts and no published ports. Installed images are reused; a missing `caddy:2` image is downloaded during a live run. Preview runs disposable validation when the image is already installed and otherwise defers validation until the live run.

Deployment uses `pull: missing`, `build: never`, `recreate: auto`, and no orphan removal. A stale Caddyfile bind (possible after an atomic host-file replacement) is detected by comparing the mounted checksum with the checked host file and forces container recreation to refresh that mount. After deployment, the role compares adapted Caddyfile JSON with the running configuration through the container-local admin API. If they differ, it uses `caddy reload` for a graceful update. This relies on the image's `wget` and `sha256sum` utilities and Caddy's default localhost admin API. The admin API is not published to the host. Preview does not perform the active-configuration comparison/reload.

Six route checks use host DNS and trusted TLS: Vaultwarden health, Portainer API, Pi-hole admin, Homepage, Backrest, and the interview assistant. Login redirects are followed with certificate validation. All upstreams must be running, including `nextapp`, whose application project is outside this repository. Override `homelab_caddy_route_checks` for a different intended set. For a replacement-host bootstrap before upstreams are started, use `-e homelab_caddy_check_routes=false`, then rerun with the default checks after deploying upstreams. Core recovery, mount and configuration validation still runs. These checks do not exercise user authentication or public application access.

Configuration remains at `apps/caddy/Caddyfile`; edit it and rerun the playbook. Update absolute Compose data paths together with inventory when moving the checkout. See [Caddy command-line validation and reload](https://caddyserver.com/docs/command-line).

Validation on 2026-10-19: syntax, preview, deployment, and repeat passed with `changed=0`, `failed=0`. Both live runs verified all six HTTPS routes (`ok=22`). Image, ports, environment, mounts, shared network ID, Caddyfile, and all four CA certificate/key contents, ownership and modes were verified unchanged. Missing CA-key and invalid-Caddyfile fixtures stopped before deployment. A separate container with no network or published ports verified configuration comparison, graceful reload, unchanged comparison, stale-file-bind detection, and bind refresh after recreation, using no production CA data. All 17 production health checks passed afterwards. A full replacement-host rebuild and CA renewal were not exercised.

## Homepage deployment

Legacy procedure: the owner retired Homepage on 2026-12-02 and does not plan to
use it. Do not include this playbook in normal deployment/recovery. The definition
and historical validation below are retained; explicitly running it can recreate
the retired container. Related Caddy/DNS/widget cleanup is pending. The shared
`homelab_homepage_ca_path` is still used by other services and must be preserved.

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook homepage.yml --syntax-check
ansible-playbook homepage.yml --check --diff
ansible-playbook homepage.yml
```

`homepage.yml` runs the read-only preflight, verifies required runtime config files and the external `proxy` network, validates Compose without printing expanded configuration, and deploys only the existing `homepage` project through `community.docker.docker_compose_v2`. It waits up to 120 seconds for the container's health check, then requests `https://dashboard.home.arpa` through host DNS and Caddy with certificate verification using Caddy's local CA. Preview mode skips that post-deployment HTTP check.

Compose remains the service definition at `apps/homepage/docker-compose.yml`. Deployment uses `pull: missing`, `build: never`, and `recreate: auto`: an installed image is reused; a missing image may be downloaded; configuration or local-image changes can recreate Homepage. It does not remove orphan containers or run another Compose project. Watchtower remains enabled under the existing definition and can update the image independently.

Restore `data/homepage/config` from backup before rebuilding. The role requires `settings.yaml`, `services.yaml`, `widgets.yaml`, and `docker.yaml`; it preserves their contents, ownership, and modes. Other configuration and customizations remain in the same directory. Current top-level config files belong to `pentagon-admin:pentagon-admin` (0644 or 0664), and the config directory is 0755. The current image runs as root, which can read those files and the mounted Docker socket. This role does not render widget credentials, change runtime ownership, or generate a replacement dashboard.

Caddy, its restored local CA, local DNS for `dashboard.home.arpa`, and the `proxy` network must already work. Prepare a new host with `prepare.yml` and restore runtime config first. Compose bind paths are currently absolute; update them together with inventory variables when moving the repository. URL and CA path are configurable with `homelab_homepage_url` and `homelab_homepage_ca_path`.

References: [Compose deployment module](https://docs.ansible.com/projects/ansible/latest/collections/community/docker/docker_compose_v2_module.html).

Homepage validation on 2026-10-11: syntax and preview passed; the first deployment reconciled the existing container (`changed=1`), and the repeat completed with `changed=0`, `failed=0`. Both live runs passed the HTTPS route check. Existing top-level runtime config contents, owners, groups, and modes were unchanged. The deployed image was the same local image used before deployment.

## Portainer deployment

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook portainer.yml --syntax-check
ansible-playbook portainer.yml --check --diff
ansible-playbook portainer.yml
```

The role requires the restored `data/portainer/data/portainer.db`, the existing `proxy` network, and Caddy's local CA. It preserves the database and existing directory ownership. The current data directory is owned by `pentagon-admin:pentagon-admin` with mode 0755; `portainer.db` is 0600. The current Portainer image runs as root (empty Docker user setting) and mounts the Docker socket. Restore the complete Portainer data directory before rebuilding; the database check prevents accidentally initializing a new instance.

Deployment reuses `apps/portainer/docker-compose.yml` with `pull: missing`, `build: never`, `recreate: auto`, and no orphan removal. An existing image is reused; a missing image can be downloaded. Configuration or image changes can recreate the container. Watchtower remains enabled in the Compose definition. After deployment, the role verifies `https://docker.home.arpa/api/status` through DNS and Caddy using the local CA and requires an API version in the response. This checks API reachability, not administrator authentication or widget authorization. Configure the route with `homelab_portainer_url` and `homelab_portainer_ca_path`.

Without Vault variables, the existing `.env` content is preserved and its permissions are restricted to 0600. Portainer can start with a blank `PORTAINER_HOMEPAGE_WIDGET_KEY` during initial setup. Homepage discovers the Portainer widget after a real access token is saved in that setting and the playbook is rerun. Compose validation and deployment output are hidden because container labels can include the Homepage API key.

Validation on 2026-10-19: syntax and production preview passed; deployment reconciled Portainer and restricted `.env` permissions (`changed=2`), and a repeat passed with `changed=0`, `failed=0`. Both deployments passed the HTTPS API check. Existing `.env` contents were verified unchanged, and the existing local image was reused.

## Portainer secret recovery with Ansible Vault

Recommended: store a separate Vault password in your password manager and supply it interactively. Vault encrypts the saved service key; the running application still needs a plaintext `.env`, restricted to mode 0600. Keep the Vault password outside this server and available during disaster recovery.

Create the encrypted variables file from the existing working key:

```bash
cd ~/Projects/pentagon-homelab/ansible
python3 import-portainer-vault.py
```

The helper prompts for a new Vault password, reads the existing key without printing it, and creates `vars/portainer.vault.yml` with mode 0600. It writes no additional plaintext copy, refuses to overwrite an existing destination, and leaves the source `.env` unchanged. It rejects empty keys, unsupported characters, and additional environment assignments. `--vault-password-file /path/to/file` is available if an external password file is already managed. Never put a real password or API key in a command-line argument or chat.

Use the encrypted variables for rendering and deployment:

```bash
ansible-playbook portainer.yml -e @vars/portainer.vault.yml --ask-vault-pass --check --diff
ansible-playbook portainer.yml -e @vars/portainer.vault.yml --ask-vault-pass
```

The variables file supplies `vault_portainer_homepage_widget_key`; the role renders only `PORTAINER_HOMEPAGE_WIDGET_KEY` using the existing key, with secret output and template diffs suppressed. During preview the template is not written, so Compose uses the currently installed `.env`. If `.env` is missing, preview skips Compose validation/deployment; a live run renders it before running Compose. Do not use the example placeholder as a real credential.

Both `.env` and `vars/*.vault.yml` are ignored by Git. Save the encrypted variables file with your recovery material as well as keeping its unlock password in your password manager. The existing runtime secret remains in the configured backups; adding Vault here does not replicate backups outside the server. The user initialized the production variables file locally on 2026-10-19. Its encrypted header, mode 0600, and Git exclusion are verified; the user-provided production run confirms successful decryption and deployment (`ok=15`, `changed=1`, `failed=0`, `unreachable=0`). Only environment rendering changed; Compose deployment and the HTTPS API check reported `ok`. On 2026-10-21 the local finish helper verified two production-Vault runs, both `ok=15`, `changed=0`, `unreachable=0`, `failed=0`, including the HTTPS API check.

Validation on 2026-10-19 used a disposable fixture key and password: encrypted import and template rendering passed, encrypted files and rendered `.env` were 0600, an existing Vault could not be overwritten, empty keys were rejected, and `--diff` output contained no fixture key. Temporary validation files were removed.

References: [Ansible Vault](https://docs.ansible.com/projects/ansible/latest/vault_guide/vault.html), [Compose deployment module](https://docs.ansible.com/projects/ansible/latest/collections/community/docker/docker_compose_v2_module.html).

## Watchtower deployment

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook watchtower.yml --syntax-check
ansible-playbook watchtower.yml --check --diff
ansible-playbook watchtower.yml
```

The role requires the versioned `apps/watchtower/docker-compose.yml`, a running Docker daemon with its socket at `/var/run/docker.sock`, and the existing `proxy` network. It validates Compose, deploys only the `watchtower` project, waits for Docker health, and explicitly runs the image's `/watchtower --health-check` command. Preview skips the explicit health command. Watchtower has no application data directory, local environment file, or service secret to restore; its configuration is in Compose. Host preparation and access to the container registry are needed on a replacement host without the image.

Deployment uses `pull: missing`, `build: never`, `recreate: auto`, and no orphan removal. It reuses an existing image; a missing image may be downloaded, and configuration/local-image changes can recreate Watchtower. The Compose command remains `--cleanup --label-enable --schedule "0 0 4 * * *"`; scheduling follows the container's timezone. `DOCKER_API_VERSION=1.44`, the restart policy, and the existing socket mount are preserved. The role invokes Watchtower's health-check mode; automatic container updates continue under its existing schedule and label selection.

The image currently runs as root (empty Docker user setting). The Docker socket is `root:docker`, mode 0660; this role checks that it is a socket and does not change its ownership or permissions. There is no public Watchtower HTTP route; its built-in container health check is used for post-deployment verification.

Validation on 2026-10-19: syntax, production preview, deployment, and repeat passed. Preview reported `changed=0`; both live runs reported `ok=13`, `changed=0`, `failed=0`, including the explicit built-in health check. The existing image, command/schedule, environment, socket mount, restart policy, and Compose file contents were verified unchanged. All 17 production health checks passed afterwards. This validates deployment against the current host; a replacement-host rebuild and an actual automatic image update were not exercised.

## Vaultwarden deployment

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook vaultwarden.yml --syntax-check
ansible-playbook vaultwarden.yml --check --diff
ansible-playbook vaultwarden.yml
```

Restore the complete `data/vaultwarden/data` directory before deployment, along with Caddy's local CA. The role requires a real directory and nonempty, regular `db.sqlite3` and `rsa_key.pem` files. It checks SQLite through a read-only connection using `PRAGMA quick_check` and requires the Vaultwarden `users` table without reading user records. This prevents a missing, corrupt, or unrelated database from silently becoming a new instance. It does not prove the presence of every expected account, vault entry, or attachment.

Restore any attachments, Send files, and admin configuration that existed in the backup. SQLite restoration must match the backup method: a raw database/WAL copy requires the matching pair; a SQLite backup requires avoiding a stale WAL from another database. Stop Vaultwarden before restoring its data and follow the [upstream recovery instructions](https://github.com/dani-garcia/vaultwarden/wiki/Backing-up-your-vault#restoring-backup-data). This deployment role does not restore, remove, or replace database files, signing keys, or WAL files.

The role requires the existing `proxy` network and validates the Compose definition, including that `/data` is a writable bind mount of exactly the directory checked above. The current Compose bind path is absolute; inventory changes must be accompanied by a matching Compose change. It deploys only the `vaultwarden` project with `pull: missing`, `build: never`, `recreate: auto`, and no orphan removal. An existing image is reused; a missing image can be downloaded, and configuration/local-image changes can recreate the container. The source Compose file retains `SIGNUPS_ALLOWED: false` and `DOMAIN: https://vault.home.arpa`.

The current image runs as root (empty Docker user setting). The data directory is owned by `pentagon-admin:pentagon-admin` with mode 0755; the database and signing key are owned by the same account with mode 0644. The role preserves existing ownership, modes, and application configuration. There is currently no service `.env` to render; the signing key remains in restored runtime data and is not copied into Git or Ansible Vault.

Deployment waits for Docker health, then checks both `/alive` and the web vault `/` through host DNS and Caddy, with Caddy's CA and certificate verification. Preview performs database/mount validation but skips HTTPS checks. Configure the checked URL and CA path with `homelab_vaultwarden_url` and `homelab_vaultwarden_ca_path`; changing the URL does not edit Compose's `DOMAIN` or Caddy. These checks establish service reachability, not a user login, vault decryption, or a complete recovery exercise.

Validation on 2026-10-19: syntax, production preview, deployment, and repeat passed (`changed=0`, `failed=0`). Both live runs passed the SQLite check and both HTTPS endpoints (`ok=15`). The running image, environment, data mount, restart policy, signing-key contents, existing data-directory/database/key ownership and modes, and Compose file were verified unchanged. Disposable fixtures confirmed that a missing database, an invalid database, and a mismatch between checked data and the Compose mount all stop before deployment. All 17 production health checks passed afterwards.

## Backrest deployment

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook backrest.yml --syntax-check
ansible-playbook backrest.yml --check --diff
ansible-playbook backrest.yml
```

Restore the complete Backrest configuration and data directories, the local Restic repository, and Caddy's CA first. The role requires `config/config.json`, `data/kvdb.sqlite`, `data/oplog.sqlite`, and `backups/restic/config`. It supports the current single repository at `/repos/restic` and the plan identified by `homelab_backrest_plan` (default `pentagon-backup`). It verifies the saved repository password by opening the encrypted repository configuration with `restic --no-cache --no-lock cat config`; the password is passed through the subprocess environment and all credential-related task output is hidden. This reads configuration without initializing, backing up, restoring, pruning, or checking the whole repository.

All six Compose mounts are verified against inventory, including the read-only source checkout. Existing runtime ownership and permissions are preserved; only missing cache/temporary directories are created as the homelab account with mode 0700. Current config is root-owned 0600, state databases belong to the homelab account with mode 0644, and existing Backrest directories are 0775. Restore the complete data directory, including its signing secret and database/WAL files, to retain history and sessions. The current image runs as root.

Before reconciling a running Backrest, the role waits up to about a minute for operations reported as `STATUS_INPROGRESS` to finish. Future scheduled operations do not block deployment. It then deploys only Backrest with `pull: missing`, `build: never`, and `recreate: auto`, and checks the HTTPS UI and saved plan history through the API. Authentication is currently disabled in Backrest; enabling it requires adding authenticated API verification. URL and CA are configurable with `homelab_backrest_url` and `homelab_backrest_ca_path`. See [Backrest configuration recovery guidance](https://garethgeorge.github.io/backrest/introduction/getting-started).

## Unbound deployment

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook unbound.yml --syntax-check
ansible-playbook unbound.yml --check --diff
ansible-playbook unbound.yml
```

Unbound has no persistent application data or secret to restore; its configuration is the versioned `apps/unbound/unbound.conf`. The role verifies the Compose config mount, obtains the image only if missing, and validates syntax with `unbound-checkconf` in a disposable container before deployment. The validation container uses the configuration read-only, publishes no DNS ports, and is removed afterwards. Preview also performs this validation when the image is installed; on a new host it predicts the image download and defers syntax validation to a live run. Compose may create its project network for the validation container.

The role uses the existing Compose definition with `pull: missing`, `build: never`, and `recreate: auto`. It preserves the loopback-only `127.0.0.1:5335` UDP/TCP bindings and configuration ownership/permissions. It then queries `homelab_unbound_test_name` (default `example.com`) directly over UDP and TCP, requiring `NOERROR` and an IPv4 answer. These checks require working internet access; they do not verify the complete Pi-hole DNS path or every DNSSEC failure case. No shared `proxy` network is needed. The image currently runs as root. Reference: [unbound-checkconf](https://nlnetlabs.nl/documentation/unbound/unbound-checkconf/).

## Pi-hole deployment

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook pihole.yml --syntax-check
ansible-playbook pihole.yml --check --diff
ansible-playbook pihole.yml
```

Restore both `data/pihole/etc-pihole` and `data/pihole/etc-dnsmasq.d`, including the complete configuration/databases, and Caddy's local CA. Start Unbound first and have Caddy available for the final web check. The role requires nonempty `pihole.toml`, `gravity.db`, `pihole-FTL.db`, and generated `dnsmasq.conf`; it does not initialize replacement data. The target's system Python needs `tomllib` (Python 3.11 or newer).

Preflight parses the restored TOML privately, requires the saved API password hash, verifies the expected Unbound upstream and DNS port, and rejects enabled conditional forwarding because of the previous [DNS loop incident](../incidents/2026-03-08-dns-loop.md). It also requires configured IPv4 records for the six local service names in `homelab_pihole_local_names`. Only those records are exported for verification; credentials are not printed. `gravity.db` is checked through a read-only SQLite connection using `PRAGMA quick_check` and required table names. The larger query-history database is checked for presence, not scanned or exposed.

The role verifies host networking and both writable data mounts against inventory. It rejects Compose environment overrides for the restored DNS upstreams, local records, conditional forwarding, DNS port, or password; review the role when intentionally moving those settings into environment variables. Pi-hole makes environment-managed settings read-only in the UI, so this role keeps the current runtime configuration authoritative. See [Pi-hole configuration precedence](https://docs.pi-hole.net/docker/configuration/).

Unbound must answer over UDP and TCP at `127.0.0.1:5335` before deployment. A disposable container runs `pihole-FTL dnsmasq-test` with networking disabled, no published ports, and both restored directories mounted read-only. Preview performs native validation when the image is installed; if missing, preview predicts the image download and defers that validation to the live run. Deployment uses the existing Compose definition with `pull: missing`, `build: never`, `recreate: auto`, no orphan removal, and a wait for Docker health. It preserves host networking, 128 MiB shared memory, configured web port 8081, timezone, and existing runtime settings. The current image runs as root; this role adds no Docker capabilities or new host services.

After deployment, public IPv4 resolution is checked through Pi-hole at `127.0.0.1:53` over UDP and TCP. Each required local name is checked over both protocols against its restored IPv4 record. The admin page is then checked through host DNS and Caddy with trusted TLS, following the normal login redirect. Defaults are `homelab_pihole_url: https://pihole.home.arpa`, `homelab_pihole_ca_path: "{{ homelab_homepage_ca_path }}"`, and public query name `example.com`. The current upstream layout is specifically Unbound on loopback port 5335; changing it requires reviewing both validation and DNS checks.

No configuration, password, blocklist, DNS record, ownership or permission is rendered/changed by the role. Existing `etc-pihole` is owned by the homelab account with mode 0775, `etc-dnsmasq.d` is 0755, `pihole.toml` and query-history database are 0640, and `gravity.db` is 0664. The legacy directory remains mounted with its existing activation setting; the role does not enable it. Upstream internet access and running Caddy are required for the final checks. DNS/HTTP checks do not test every filtering rule, DHCP behavior, IPv6 resolution, or an authenticated admin login. The separately managed adapter can verify authenticated Pi-hole API access.

Validation on 2026-10-19: syntax, production preview, deployment and repeat passed with `changed=0`, `failed=0` (live runs `ok=19`). Unbound preflight, native DNS syntax validation, public DNS over UDP/TCP, all six local IPv4 records over both protocols, and trusted HTTPS administration passed. The running image, host networking, shared memory, mounts, environment, saved DNS settings, password hash, entire TOML contents, and checked file ownership/modes were verified unchanged. Disposable fixtures rejected missing settings, corrupt gravity data, an unsafe upstream, enabled conditional forwarding, and invalid DNS syntax before deployment. Authenticated API access through the existing adapter and all 17 production health checks passed afterwards. A full new-host rebuild and every filtering rule were not exercised.

## Pi-hole adapter deployment

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook pihole-adapter.yml --syntax-check
ansible-playbook pihole-adapter.yml --check --diff
ansible-playbook pihole-adapter.yml
# Rebuild after changing app.py, requirements.txt, or Dockerfile:
ansible-playbook pihole-adapter.yml -e homelab_pihole_adapter_build=always
```

Restore `apps/pihole-adapter/.env`, prepare the `proxy` network, and start Pi-hole first. Versioned `.env.example` lists the required settings without credentials. The role validates nonempty credentials, an HTTP(S) base URL, and timeout/cache settings without displaying values. It preserves `.env` contents and ownership and restricts its mode to 0600. The adapter has no persistent data volume. The current image runs as root; source and environment files belong to the homelab account.

Unlike the registry-image services, this service is built locally. `homelab_pihole_adapter_build` defaults to `policy`: reuse an existing image, or let Compose build a missing image. Use `always` explicitly to apply changed sources; restore the default policy for unchanged repeat runs. A fresh build needs registry/package-network access. `.dockerignore` excludes local `.env` files from the build context. Installed sources, dependency versions, and container runtime are described by the existing Dockerfile and requirements file.

Post-deployment checks use the private `proxy` address: `/health` must return `ok: true`, and `/pihole-summary` must return `status: online`, exercising Pi-hole authentication and statistics retrieval. Summary responses and container details are hidden from Ansible output. These checks do not expose a new host port or public route. Session tokens and upstream error details are excluded from application logs and error responses; useful status codes and exception types remain. Three tests cover token privacy through the session lifecycle, malformed authentication responses, and summary exceptions. Run them against the built image with no networking:

```bash
cd ~/Projects/pentagon-homelab
sudo docker run --rm --network none --entrypoint python \
  --mount type=bind,src="$PWD/apps/pihole-adapter/test_app.py",dst=/app/test_app.py,readonly \
  pihole-adapter-pihole-adapter -B -m unittest test_app -v
```

Backrest/Unbound/adapter validation on 2026-10-19: all three playbooks passed syntax, preview, deployment and unchanged default-policy repeats. Backrest reconciled once (`changed=1`), then its final run with the active-operation guard passed with `changed=0`; repository password verification, HTTPS UI and saved history checks passed. Unbound reported `changed=0` throughout, including syntax validation and UDP/TCP DNS checks. The adapter was rebuilt for the privacy fix and its `.env` restricted to 0600 (`changed=2`); repeat reported `changed=0` and authenticated summary checks passed. All three privacy regression tests passed against the new image, and the deployed application source matches the checkout. Disposable fixtures verified missing Backrest recovery files, missing adapter environment, and invalid Unbound syntax stop before deployment. All 17 production health checks passed afterwards. These checks do not exercise a new-host build, complete repository integrity, or external recovery.

## Cloudflare Tunnel deployment

Current tracked Compose and the observed deployment use `TUNNEL_TOKEN` from
private `apps/cloudflared/.env`, with remotely managed ingress and no local config
mount. The `cloudflared.yml` and `cloudflared-config.yml` roles below still expect
the former locally managed config/JSON credentials; they are not compatible with
this token deployment. Do not apply them until they are aligned with token mode.
The following procedure describes the legacy mode only. See
[the token recovery correction](../reports/2026-12-02-cloudflared-recovery-mode.md).

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook cloudflared.yml --syntax-check
ansible-playbook cloudflared.yml --check --diff
ansible-playbook cloudflared.yml
```

Restore the complete ignored `data/cloudflared` directory, including config and the
named tunnel credential JSON. The role validates UUID/credential matching, credential
path, secret shape and final HTTP-404 catch-all. It preserves restored identity and
credentials. Shared host networking, read-only mount, non-root UID/GID 65532 and
loopback metrics at `127.0.0.1:20241` remain. No orphan removal is enabled.

Native ingress validation uses an isolated container with a read-only mount. A live
run reconciles only the connector, waits for `/ready` and checks `https://vladjik.dev/`.
The origin on port 9090 belongs to an external application; restore it separately.
`cloudflared.yml` preserves existing runtime routes; use `cloudflared-config.yml`
for reviewed routing changes. [Managed settings](MANAGED_CONFIGURATION.md) describe
candidate validation and rollback. Neither playbook changes Cloudflare DNS/account state.

## Monitoring and recovery jobs

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook scheduled-jobs.yml --syntax-check
ansible-playbook scheduled-jobs.yml --check
# Separate host application stage only:
ansible-playbook scheduled-jobs.yml
```

The `scheduled_jobs` role installs versioned scripts/configuration and monitor,
Telegram-status and weekly recovery services/timers. It validates the complete staged
unit set before installation. Source paths are replaced with `homelab_repo_path`.
Canonical scripts remain in `scripts/`; units/config remain in `monitoring/`.

Prerequisites: systemd, Docker, curl, dig (`bind9-dnsutils` in host prerequisites),
Restic, Python/PyYAML; restored Caddy CA,
Backrest configuration, local Restic repository/lock directory, Vaultwarden container
and private Telegram monitoring credentials. No retired database is required. The role
builds `homelab-recovery-client:v1` from `scripts/recovery-client` if absent; network
access is needed to obtain its Debian/Python/cryptography dependencies on first build.
The actual verifier runs with no external network and `--pull never`.

Runtime state directories remain root-only 0700, credentials 0600. The role does not
reset alert cursors/claims or restore stale state. It configures the private bot menu
only in live mode, and preserves the existing Telegram bot/recipient identity.
The role does not remove old installed units; use the explicit
[retirement host plan](../docs/matrix-retirement.md) to archive and disable them.
Syntax/unit tests establish repository consistency, not deployment or recovery success.
Earlier deployment observations remain in dated [reports](../reports/).

## Managed settings and recovery staging

The historical seven-item action list is retained in [ACTION_LIST.md](../ACTION_LIST.md). Current changes follow the component guides and retirement plan. Managed tunnel configuration and adapter Vault support are documented in [managed configuration](MANAGED_CONFIGURATION.md). New configuration playbooks validate candidates before writing and preserve restored identities/secrets; the original deployment playbooks still work with restored runtime files.

[Recovery staging](RECOVERY_STAGING.md) builds a source archive and encrypted, verified latest-snapshot repository, then copies them into a new inactive directory on an identity-verified replacement. It refuses overwrites and does not extract or deploy anything. Actual separate-host staging remains untested.

The weekly recovery service now tests Vaultwarden. Earlier expanded recovery evidence is historical; see [the batch report](../reports/2026-10-21-action-batch.md).
