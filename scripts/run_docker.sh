#!/usr/bin/env bash
# Run Codex Offline in Docker (host network so it can reach local Ollama)
set -euo pipefail
IMAGE="${IMAGE:-codex-offline:latest}"
docker build -t "$IMAGE" .
docker run --rm -it \
  -p 8080:8080 \
  -v "$(pwd)/workspaces:/app/workspaces" \
  -v "$(pwd)/config:/app/config:ro" \
  --add-host=host.docker.internal:host-gateway \
  -e CODEX_API_KEY="${CODEX_API_KEY:-ollama}" \
  "$IMAGE"
