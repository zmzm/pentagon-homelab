# 🏗 Homelab Architecture

Infrastructure overview for the Pentagon homelab.

---

# High Level Architecture

Clients access most HTTP services through Caddy on the shared `proxy` Docker network.

```text
Clients / browsers
        │
        ▼
      Caddy
        │
 ┌──────┼───────────────┬───────────────┬───────────────┬──────────────┐
 │      │               │               │               │              │
 ▼      ▼               ▼               ▼               ▼              ▼
Vaultwarden        Portainer        Homepage        Backrest        Pi-hole
(passwords)        (Docker UI)       (retired)      (backups)       (DNS UI)
```

`interview-assistant.home.arpa` is still present in the Caddyfile and points to `nextapp:4000`, but there is no local `apps/nextapp` compose project in this repository.

Homepage was intentionally retired by the owner on 2026-12-02 and is no longer
deployed or monitored. Its retained route and deployment assets are legacy
configuration awaiting coordinated cleanup, not an expected running application.

---

# Public access

Cloudflare Tunnel remains for `vladjik.dev` at `http://127.0.0.1:9090`, an application
managed outside this repository. Preserve its named-tunnel identity and credentials.
The tracked desired ingress is in Ansible; the live configuration remains private.

---

# Personal Agent

The current Hermes configuration uses GLM and Telegram through outbound connections. CLI, Telegram and cron
share an explicit personal MCP tool selection:

```text
Hermes → MCP stdio bridge → gateway → Knowledge Router / FlowForge planning API / read-only FlowForge inspector
                                  └→ isolated Docker broker (inspect/log/restart)
```

Service discovery stops at the gateway: `homelab_list_services` reads only
`policy.services` and returns configured identifiers and restart levels. It does
not contact the broker or Docker and makes no claim about running or healthy
services. Restart levels are informational; the existing gateway policy and
trusted approval process still decide whether a requested restart may execute.
The diagnosis skill discovers coverage when needed and requires the user to
resolve genuinely ambiguous targets.

The trusted Telegram approval listener uses a second bot, separate from Hermes'
conversation bot, and accepts decisions only from the configured user in their
private home chat. It polls approved planning runs through the gateway and sends
full UTF-8 Markdown attachments from sanitized responses. It never reads raw
runner output or asks a model to summarize plans. Durable send claims prevent
automatic replay of ambiguous sends/uploads; incomplete delivery retains a failure
record and bounded text fallback. See [Telegram-only setup](apps/hermes/README.md#telegram-only-setup)
for cutover and recovery. Historical Matrix agent evidence does not establish live
acceptance of this replacement. Matrix retirement and retained historical records are described in the
[host application plan](docs/matrix-retirement.md).

The stack is deployed through `apps/hermes/docker-compose.yml` without published
host ports. Only the broker has a Docker socket; Hermes cannot reach its
operations network, and the gateway has no internet egress. See
[components and boundaries](apps/hermes/README.md#components-and-boundaries) and
[service discovery deployment](reports/2026-10-22-homelab-service-discovery.md).

---

# DNS Architecture

```text
Clients
   │
   ▼
Pi-hole
   │
   ▼
Unbound
   │
   ▼
Internet DNS root servers
```

Pi-hole handles DNS filtering and local domain resolution. Unbound acts as the recursive resolver on `127.0.0.1:5335`.

---

# Service Layout

```text
homelab/
├── apps/
│   ├── backrest
│   ├── caddy
│   ├── cloudflared
│   ├── flowforge
│   ├── pentagon-gateway
│   ├── hermes
│   ├── homepage
│   ├── pihole
│   ├── pihole-adapter
│   ├── portainer
│   ├── smalltv-dashboard
│   ├── unbound
│   ├── vaultwarden
│   └── watchtower
├── backups/
├── data/
└── incidents/
```

- `apps/` contains Docker Compose projects and static configuration.
- `data/` contains persistent service data mounted into containers.
- `backups/` contains the local Restic repository. A separate encrypted repository was initialized on the PNY USB drive under `homelab-backups/restic`, but its first copy was interrupted by USB I/O errors and is unverified; see [USB backup operations](OPERATIONS.md#usb-backup-copy).
- `incidents/` contains postmortems and troubleshooting notes.

`data/`, `backups/`, and real `.env` files are intentionally excluded from Git.

---

# Reverse Proxy Routing

```text
vault.home.arpa                → vaultwarden:80
docker.home.arpa               → portainer:9000
pihole.home.arpa               → 100.89.74.43:8081
interview-assistant.home.arpa  → nextapp:4000
dashboard.home.arpa            → homepage:3000 (retired; legacy route retained)
backrest.home.arpa             → backrest:9898
```

---

# Container Overview

```text
caddy           → reverse proxy
vaultwarden     → password manager
pihole          → DNS and ad blocking
pihole-adapter  → Pi-hole summary API for SmallTV (legacy Homepage integration)
unbound         → recursive DNS resolver
portainer       → Docker management UI
homepage        → retired; absent and excluded from monitoring
backrest        → Restic backup UI
cloudflared     → Cloudflare tunnel
watchtower      → automated container updates
```

---

# Lightweight Monitoring

`homelab-monitor.timer` checks disk, nine configured core containers, Vaultwarden
and Backrest HTTPS endpoints, local Pi-hole DNS, Unbound resolution, Backrest history
and weekly recovery results every five minutes. It logs changes/reminders locally
and sends bounded Telegram summaries with allowlisted check names and next steps.
`homelab-telegram-status.timer` answers private `/status` requests with fresh checks
and RAM usage. Telegram credentials, cursors and delivery claims remain separate
from agent credentials/state. Hermes and SmallTV containers are outside this scope.
See [monitoring](monitoring/README.md) for retry and evidence limits.

---

# Security Notes

- Internal TLS is handled by Caddy for configured routes.
- Vaultwarden is exposed through the reverse proxy.
- DNS queries are filtered by Pi-hole and resolved through Unbound.
- Docker services are split between the shared `proxy` network, service-specific networks, and host networking where required.
- Secrets live in ignored `.env` files next to the relevant compose projects.

---

# SmallTV Desk Display

The SmallTV-Ultra at `192.168.0.106` polls the JSON service at
`192.168.0.185:8096`. The Compose service uses the shared `proxy` network to
query the Pi-hole adapter and read-only host mounts for metrics. Rendering
happens on the device from JSON. Persistent notification state lives under
`data/smalltv-dashboard`; the host exporter writes an allowlisted monitoring
summary under `/var/lib/smalltv-dashboard`, mounted read-only by the service.

The documented device setup uses a custom `esp8266-dashboard` firmware and the
`homelab-five-screens` theme. Its `/clock.json` and `/dashboard.json` feeds
rotate Bialystok clock/weather (40 seconds), then host, Pi-hole, services and
backups (20 seconds each). The original layouts and 24-pixel weather date
are retained. A separate thirty-second exporter publishes an allowlisted
summary from the existing private five-minute monitoring state. Weather is refreshed from Open-Meteo every ten
minutes; see [app deployment](apps/smalltv-dashboard/DEPLOYMENT.md).

SmallTV native night mode blanks the screen from 23:00 to 07:00 Europe/Warsaw.
The dashboard also sends bounded red/yellow problem and green recovery overlays,
with persistent deduplication, six-hour reminders and matching quiet hours.
Notification readiness is exposed at `/notifications.json`; details and rebuild
steps are in [the app guide](apps/smalltv-dashboard/README.md).
