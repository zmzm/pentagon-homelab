# 🚨 Incident Report

Incident postmortem template for the Pentagon homelab.

---

# Incident Information

Incident ID: HL-2026-11-28-001

Date: 2026-11-28

Severity:
- Low

Status:
- Resolved

---

# Summary

The `personal-agent-flowforge-execute-1` container consumed 100% of one CPU for about 1 hour 50 minutes after a FlowForge task completed.

An orphaned `nx --version` child process was stuck in the Nx WASM fallback binary because the container's `/tmp` is mounted `noexec`. The flowforge execution record was already `DONE`; no task output was lost.

---

# Impact

What was affected:

- One of the two CPUs allocated to `personal-agent-flowforge-execute-1` was pegged at ~100%
- Orphaned process tree remained after the FlowForge execution was marked complete
- Wasted capacity could delay subsequent FlowForge executions on the same container

Affected services:

- `personal-agent-flowforge-execute-1`

Not affected:

- FlowForge API, Hermes, gateway, approvals, knowledge router, or other homelab services
- Completed execution record for task `f11-d1` (`DONE`, `success: true`)
- No data loss, no credential exposure, no state deletion

---

# Timeline

14:06:45 — Orphaned shell spawned in the execute container: `NX_DAEMON=false pnpm exec nx --version; pnpm exec nx run backend:test --skip-nx-cache`  
14:23:41 — FlowForge execution `a1908f70-...` started for task `f11-d1`  
14:54:14 — Execution marked `DONE`; orphaned shell/child were not reaped  
15:53 — User reported the container consuming 100% CPU  
15:54 — Investigation found host PID 295708 / container PID 27 (`nx.js --version`) at 99.7% CPU  
15:56 — Reproduced inside the container; host reproduction succeeded immediately  
15:57 — CPU profile showed all samples in Nx WASM initialization; `/tmp` confirmed `noexec`  
15:59 — Verified `NX_NATIVE_FILE_CACHE_DIRECTORY=/state/nx-native-cache` made Nx exit normally  
16:00 — Added the env var to Compose and recreated only `flowforge-execute`  
16:01 — Orphan gone, CPU 0.01%, `nx --version` verified working

---

# Detection

How was the incident discovered:

- Manual observation of sustained 100% CPU usage on the FlowForge execute container

Commands used:

    docker stats personal-agent-flowforge-execute-1 --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.PIDs}}'
    ps -eo pid,ppid,pcpu,etime,comm,args --sort=-pcpu | head
    docker top personal-agent-flowforge-execute-1 -eo pid,ppid,pcpu,etime,stat,args

---

# Root Cause

A FlowForge task's shell command was left orphaned after the execution pipeline finished. Its child `pnpm exec nx --version` never exited.

Nx 21.5.3 copies its native `.node` binding into a workspace-specific cache directory under `os.tmpdir()` before loading it. In this container `/tmp` is a `tmpfs` mounted with `noexec`, so loading the copied `.node` file fails. Nx then falls back to `nx.wasi.cjs`; under the container's Node 24.22.3 runtime, WASM instantiation loops indefinitely and burns a full CPU core.

The host was unaffected because host `/tmp` is executable and the host runs Node 26.13.1.

Contributing factors:

- Container root filesystem is `read_only`, with `tmpfs` used for `/tmp`
- Nx WASM fallback has no timeout or failure guard
- Orphaned child processes survived the completed FlowForge execution
- Empty container logs gave no direct signal; CPU profiling was required

---

# Investigation

Commands and tools used:

Check top CPU processes on the host:

    ps -eo pid,ppid,pcpu,pmem,etime,comm,args --sort=-pcpu | head -30

Check container CPU and process tree:

    docker stats personal-agent-flowforge-execute-1 --no-stream
    docker top personal-agent-flowforge-execute-1 -eo pid,ppid,pcpu,etime,stat,args

Inspect process state:

    tr '\0' ' ' < /proc/295708/cmdline
    cat /proc/295708/status

Check execution records and run logs:

    python3 -c 'import json; print(json.load(open(".../execution-a1908f70-....json")))'
    grep -n 'nx --version\|backend:test' .../20261128_132341_..._f11-d1.log

Reproduce inside and outside the container:

    timeout 15s env NX_DAEMON=false pnpm exec nx --version
    docker exec -u 1000:1000 personal-agent-flowforge-execute-1 sh -c 'cd /home/pentagon-admin/Projects/mentory && timeout 15s env NX_DAEMON=false pnpm exec nx --version'

Capture a CPU profile via the Node inspector:

    kill -USR1 <pid>
    curl http://127.0.0.1:9229/json/list
    Profiler.enable / Profiler.setSamplingInterval / Profiler.start / Profiler.stop over CDP

Profile result: essentially all samples were in `wasm-function[2948]` under `instantiateNapiModuleSync` from `nx.wasi.cjs`.

Check mount flags:

    docker exec personal-agent-flowforge-execute-1 sh -c 'grep " /tmp " /proc/mounts'
    tmpfs /tmp tmpfs rw,nosuid,nodev,noexec,relatime,size=262144k 0 0

Confirm the workaround:

    docker exec -u 1000:1000 personal-agent-flowforge-execute-1 sh -c 'env NX_NATIVE_FILE_CACHE_DIRECTORY=/state/nx-native-cache pnpm exec nx --version'

---

# Resolution

Steps taken:

1. Identified the orphaned `nx.js --version` process as the CPU consumer
2. Confirmed the container's `/tmp` is `noexec`, breaking Nx's native binding cache
3. Confirmed the WASM fallback loop with a CPU profile
4. Added `NX_NATIVE_FILE_CACHE_DIRECTORY: /state/nx-native-cache` to the `flowforge-execute` service environment in `apps/hermes/docker-compose.yml`
5. Recreated only the execute container with `docker compose up -d --no-deps --force-recreate flowforge-execute`
6. Verified the orphan was terminated and Nx works normally

Commands:

    docker compose config --quiet
    docker compose up -d --no-deps --force-recreate flowforge-execute

No image rebuild, state deletion, token rotation, or changes to other services were performed.

---

# Recovery Verification

Verification steps:

    docker stats personal-agent-flowforge-execute-1 --no-stream --format '{{.CPUPerc}} {{.PIDs}}'
    # 0.01% 2

    docker top personal-agent-flowforge-execute-1 -eo pid,pcpu,args | grep 'nx.js --version'
    # no output

    docker exec -u 1000:1000 personal-agent-flowforge-execute-1 sh -c 'cd /home/pentagon-admin/Projects/mentory && timeout 15s env NX_DAEMON=false pnpm exec nx --version; echo exit=$?'
    # Nx Version:
    # - Local: v21.5.3
    # - Global: Not found
    # exit=0

    docker exec personal-agent-flowforge-execute-1 sh -c 'tr "\0" "\n" < /proc/1/environ | grep NX_NATIVE'
    # NX_NATIVE_FILE_CACHE_DIRECTORY=/state/nx-native-cache

    docker exec personal-agent-flowforge-execute-1 sh -c 'ls -la /state/nx-native-cache'
    # 21.5.3-nx.linux-arm64-gnu.node owned by node:node

---

# Lessons Learned

- FlowForge can mark an execution `DONE` while child processes from that execution remain alive
- A `noexec` `/tmp` is incompatible with Nx's default native-binding cache behavior in this container
- Nx's WASM fallback can fail by spinning instead of exiting with an error
- Empty logs plus a single hot process make CPU profiling the fastest path to root cause
- Container and host behavior can differ materially in Node version and mount flags

---

# Preventive Actions

- Keep `NX_NATIVE_FILE_CACHE_DIRECTORY=/state/nx-native-cache` in Compose so every Nx child uses an executable, writable cache path
- Consider a startup assertion or health check that warns if the configured Nx native cache directory is missing or non-executable
- Consider making FlowForge terminate the whole child process group when a tool command times out, not just the immediate shell
- Add a container CPU alert or threshold check for sustained single-core saturation
- Avoid relying on `/tmp` for executable native modules in read-only containers

---

# Related Files

- `apps/hermes/docker-compose.yml` — `flowforge-execute` service environment
- `INCIDENT_TEMPLATE.md` — report template
- `incidents/2026-11-28-nx-wasi-cpu-spin.md` — this report
- `../flow-forge/runs/20261128_132341_9c336ab6c117406787a55a16b1397ec6_f11-d1.log` — FlowForge run log
- `data/flowforge-execute/execution-a1908f70-53c3-42f0-b53e-e73a8e109b99.json` — completed execution record
