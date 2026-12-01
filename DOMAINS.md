# 🌐 Domains

Domain routing configuration for the Pentagon homelab.

Most service domains are served through the Caddy reverse proxy. Local names use `home.arpa` and are resolved through Pi-hole.

---

# Service Domains

| Domain | Service | Target | Notes |
|------|------|------|------|
| `vault.home.arpa` | Vaultwarden | `vaultwarden:80` | Password manager, Caddy internal TLS enabled |
| `docker.home.arpa` | Portainer | `portainer:9000` | Docker management |
| `pihole.home.arpa` | Pi-hole | `100.89.74.43:8081` | DNS admin panel |
| `dashboard.home.arpa` | Homepage | `homepage:3000` | Main dashboard |
| `backrest.home.arpa` | Backrest | `backrest:9898` | Restic backup UI, Caddy internal TLS enabled |
| `interview-assistant.home.arpa` | Interview Assistant | `nextapp:4000` | Route exists in Caddyfile; no local app compose project is tracked |

---

# Reverse Proxy

Caddy configuration location:

```text
apps/caddy/Caddyfile
```

Current Caddy routes:

```text
vault.home.arpa                → vaultwarden:80
docker.home.arpa               → portainer:9000
pihole.home.arpa               → 100.89.74.43:8081
interview-assistant.home.arpa  → nextapp:4000
dashboard.home.arpa            → homepage:3000
backrest.home.arpa             → backrest:9898
```

---

# Public application access

The named Cloudflare Tunnel serves `vladjik.dev` through loopback port 9090.
Keep its credential JSON and shared connector. Retiring the old messaging route

---

# Direct / Local Access

Some services also expose host-local ports:

| Service | Port | Notes |
|------|------|------|
| Pi-hole DNS | `53` TCP/UDP | Host network DNS listener |
| SmallTV JSON dashboard | `192.168.0.185:8096` by default | LAN binding configurable with `SMALLTV_BIND_IP`; no Caddy route |
| Pi-hole | `8081` | Host network mode |
| Unbound | `127.0.0.1:5335` | Recursive DNS |

---

# DNS Flow

```text
Client
  ↓
Pi-hole
  ↓
Unbound
  ↓
Internet root DNS servers
```

---

# Notes

- Caddy handles reverse proxy routing.
- Pi-hole manages local DNS records.
- Unbound provides recursive DNS resolution.
- Cloudflared is configured separately through `data/cloudflared`, which is not committed.
