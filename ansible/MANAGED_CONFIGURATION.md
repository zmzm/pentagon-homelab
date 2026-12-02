# Managed tunnel configuration

The current Cloudflared deployment uses a token and remotely managed ingress.
The local configuration workflow described below remains legacy-only;
`cloudflared-config.yml` is not compatible with the current token-mode Compose
and must not be applied to it. See [current deployment status](README.md#cloudflare-tunnel-deployment).

`cloudflared-config.yml` adopts settings from `roles/service_configuration/defaults/main.yml`. They validate candidates using the exact installed application image, no network, read-only service data and a private temporary candidate. Candidate files are removed afterwards. The playbook then runs the existing service deployment and health checks.

Semantically unchanged configurations keep their original bytes and do not restart services. Changed validated settings are written atomically with private permissions; a running service is restarted and checked for readiness. If activation fails, existing prior configuration is restored and restarted when available. The rollback branch is implemented but a forced production failure was not exercised. The selected container must actually bind the configuration directory, preventing an unrelated service from being restarted.

```bash
cd ~/Projects/pentagon-homelab/ansible
ansible-playbook cloudflared-config.yml --check
ansible-playbook cloudflared-config.yml
```

## Tunnel routing

The tunnel configuration is built from the versioned `homelab_cloudflared_configuration` routing mapping and exactly one restored regular credential JSON. Its UUID and credential path are derived from that file. Existing identity/path changes or unmodeled settings are rejected. Native ingress validation run before writing. Missing credentials are not generated; the Cloudflare account, DNS and tunnel identity are preserved.

## Adapter Vault

`pihole-adapter.yml` accepts `vault_pihole_adapter_environment`, containing exactly `PIHOLE_BASE_URL`, `PIHOLE_PASSWORD`, `REQUEST_TIMEOUT` and `SUMMARY_CACHE_TTL`. It validates types, URL and timeouts, rejects implicit password rotation and unrelated existing assignments, then renders `.env` as 0600. Single quotes, backslashes and line breaks are refused for literal environment rendering. Credentials and diffs stay out of output. Authenticated Pi-hole summary verification follows deployment.

```bash
python3 -B import-service-vault.py pihole-adapter
ansible-playbook pihole-adapter.yml -e @vars/pihole-adapter.vault.yml --ask-vault-pass
```

Without supplied Vault values, the existing restored `.env` is preserved as before. A missing `.env` can be rendered from Vault in a live run; full preview still requires the environment file for Compose's `env_file` resolution.
