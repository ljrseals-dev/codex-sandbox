# Architecture

## Components

```
Browser UI  ←WebSocket/REST→  FastAPI (api/app.py)
                                  │
                    ┌─────────────┼─────────────┐
                    ▼             ▼             ▼
              SessionManager   LLMClient   WorkspaceSandbox
                    │             │             │
                    ▼             ▼             ▼
              AgentSession    local/remote   FS + argv exec
              (tool loop)     OpenAI-compat  (policy layer)
```

## Agent loop

1. User message appended to conversation.
2. Model called with system prompt + tools (Chat Completions format).
3. If `tool_calls` present → execute each via sandbox → append `role=tool` results.
4. Repeat until model returns plain content (delivery) or limits hit.
5. Events streamed to UI: `message_delta`, `tool_call`, `tool_result`, `final`.

## Offline LLM

Any server that implements `/v1/chat/completions` works:

- **Ollama** — `http://127.0.0.1:11434/v1`
- **LM Studio** — usually `http://127.0.0.1:1234/v1`
- **vLLM / text-generation-inference** — OpenAI-compatible mode
- **llama.cpp server** — `--api` / OpenAI shim

Set `base_url` and `model` in `config/config.yaml` or CLI flags.

## Master prompt

Located at `backend/prompts/master_system.py`. Exhaustive instructions for planning, tool use, coding standards, safety, and delivery. A compact variant exists for smaller context windows.

## Evidence & transcripts

Each session keeps an in-memory transcript of tool calls. Extending to content-addressed store (as in apple-cider) is straightforward; the interface is already event-driven.

## Extensibility

- New tools: add schema to `TOOL_SCHEMAS` + method on `WorkspaceSandbox` + dispatch in `execute`.
- Responses API: swap `LLMClient.chat` for a Responses-style client if your provider prefers it.
- Docker backend: wrap `WorkspaceSandbox` with a container-exec adapter.
