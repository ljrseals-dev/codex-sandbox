# Codex Offline

**Fully autonomous coding agent platform** with a ChatGPT-style UI, offline LLM support, and strong sandbox isolation (Docker / microVM-ready).

Inspired by Codex-style agent loops and production orchestration patterns, Codex Offline lets you run coding agents against local models (Ollama, LM Studio, vLLM, llama.cpp server, etc.) or any OpenAI-compatible Responses / Chat Completions endpoint — entirely offline if desired.

## Features

- **ChatGPT-like web UI** — conversation sidebar, streaming responses, code blocks, tool-call transparency, session management
- **Offline-first** — works with local models via OpenAI-compatible APIs (no cloud required)
- **Agentic loop** — multi-turn tool use: `list_dir`, `read_file`, `write_file`, `run_command`, `search_files`, `apply_patch`
- **Sandbox isolation** — workspace-scoped file access + optional Docker container or process isolation; killable sessions
- **Exhaustive master system prompt** — production-grade coding agent instructions
- **Session & evidence** — transcripts, content-addressed artifacts, killable agent processes
- **MicroVM / container ready** — designed to run inside Firecracker, Kata Containers, or plain Docker

## Quick start

```bash
# 1. Clone / extract
cd codex-offline

# 2. Python env
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 3. Configure (optional)
cp config/config.example.yaml config/config.yaml
# Edit base_url / model for your local LLM (Ollama default shown)

# 4. Start local model (example with Ollama)
# ollama serve &
# ollama pull qwen2.5-coder:14b   # or any coding model

# 5. Launch the app
codex-offline serve --host 127.0.0.1 --port 8080
# Open http://127.0.0.1:8080
```

### CLI agent (no UI)

```bash
export CODEX_API_KEY=ollama   # or whatever your local server expects
codex-offline run "Add a README and a simple FastAPI hello endpoint" \
  --workspace ./workspaces/demo \
  --allow-exec \
  --model qwen2.5-coder:14b
```

## Architecture (high level)

```
┌─────────────────────────────────────────────────────────┐
│  Browser (ChatGPT-style UI)                             │
│  sidebar · chat · tool cards · code viewer · kill btn   │
└──────────────────────┬──────────────────────────────────┘
                       │ WebSocket / REST
┌──────────────────────▼──────────────────────────────────┐
│  FastAPI backend                                        │
│  sessions · agent runner · streaming · process manager  │
└──────────┬───────────────────────────┬──────────────────┘
           │                           │
┌──────────▼──────────┐    ┌───────────▼──────────────────┐
│  Local / remote LLM │    │  Sandbox                     │
│  (Ollama, vLLM…)    │    │  workspace FS + optional     │
│  OpenAI-compatible  │    │  Docker / microVM container  │
└─────────────────────┘    └──────────────────────────────┘
```

## Safety model

- Writes are confined to the session workspace (symlink-resolved)
- Optional executable allow-list for `run_command`
- Environment scrubbed (API keys never reach child processes)
- Timeouts, output caps, turn limits, wall-clock limits
- Explicit “Kill session” terminates the agent process tree
- **Policy layer only** — for real isolation run the whole service (or each session) inside Docker / Firecracker / Kata. See `docs/SANDBOX.md`.

## Repository layout

```
codex-offline/
├── backend/
│   ├── agent/          # ModelRunner, tool loop, streaming
│   ├── sandbox/        # Path containment + Docker optional
│   ├── api/            # FastAPI routes + WebSocket
│   ├── prompts/        # Master system prompt + variants
│   └── models/         # Provider clients (chat + responses)
├── frontend/           # Static ChatGPT-style UI
├── config/             # YAML / JSON config
├── workspaces/         # Default session workspaces
├── docs/               # Architecture, sandbox, master prompt notes
├── scripts/            # Helpers (Docker, microVM notes)
└── tests/
```

## License

Apache-2.0

## Status

v0.1.0 — core agent loop, sandbox, ChatGPT-style UI, offline LLM support, Docker isolation path. MicroVM (Firecracker) documented as deployment mode.
