# Sandbox & isolation

Codex Offline uses a **policy sandbox** by default:

- All file writes are confined to the session workspace (symlink-resolved).
- Reads may also include optional `read_roots`.
- `run_command` is argv-only (no shell), env-scrubbed, time-limited, output-capped.
- Optional executable allow-list.
- Sessions are killable from the UI / API (process tree cancelled).

**This is not OS isolation.** A permitted command runs as a normal process and can access anything the host user can.

## Recommended isolation layers

### 1. Docker (per-session or whole service)

```bash
# Whole service
docker run --rm -it \
  -p 8080:8080 \
  -v $(pwd)/workspaces:/app/workspaces \
  -v $(pwd)/config:/app/config:ro \
  --network host \          # or none + publish only 8080
  codex-offline:latest

# Or run each agent workspace inside a short-lived container
# (see scripts/docker_session.sh for a sketch)
```

Suggested container hardening:

- `--read-only` root FS + tmpfs for `/tmp`
- `--network none` (or internal only)
- drop all capabilities, no privileged
- resource limits (`--memory`, `--cpus`)
- non-root user

### 2. MicroVM (Firecracker / Kata)

For strongest isolation, run each agent session (or the entire service) inside a microVM:

| Technology        | Notes                                              |
|-------------------|----------------------------------------------------|
| Firecracker       | Minimal attack surface; used by AWS Lambda / Fargate |
| Kata Containers   | OCI-compatible, runs under containerd/Kubernetes   |
| QEMU + cloud-init | Heavier but widely available                       |

Typical pattern:

1. Boot a minimal rootfs that contains Python + the agent binary.
2. Mount a fresh workspace volume into the guest.
3. Agent writes only inside that volume.
4. On “Kill”, terminate the microVM (not just the Python process).

### 3. Process-level hardening (always on)

Already implemented:

- `start_new_session=True` + `killpg` on timeout / cancel
- scrubbed environment (API keys never reach children)
- path containment after `realpath`
- output and turn limits

## Kill semantics

- UI **Kill** button / `POST /api/kill` → sets the session cancel event and cancels the asyncio task.
- CLI: Ctrl-C or process termination.
- In Docker/microVM mode, prefer killing the container/VM for complete teardown.

## Threat model summary

| Threat                         | Policy sandbox | Docker | MicroVM |
|--------------------------------|----------------|--------|---------|
| Accidental path escape         | Mitigated      | Strong | Strong  |
| Malicious model tool use       | Limited        | Strong | Strong  |
| Host kernel exploit            | Exposed        | Shared | Isolated|
| Persistent malware on host     | Possible       | Contained | Contained |
