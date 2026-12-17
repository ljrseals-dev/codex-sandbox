"""CLI: codex-offline serve | run"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn
    host = args.host
    port = args.port
    print(f"Codex Offline → http://{host}:{port}")
    uvicorn.run(
        "backend.api.app:app",
        host=host,
        port=port,
        reload=args.reload,
        log_level="info",
    )
    return 0


async def _run_agent(args: argparse.Namespace) -> int:
    from backend.agent.runner import AgentSession, RunLimits
    from backend.models.client import LLMClient
    from backend.sandbox.workspace import WorkspaceSandbox

    workspace = Path(args.workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)

    client = LLMClient(
        base_url=args.base_url,
        model=args.model,
        api_key_env=args.api_key_env,
    )
    sandbox = WorkspaceSandbox(
        str(workspace),
        allow_exec=args.allow_exec,
        allowed_executables=args.allow_executable,
    )
    sess = AgentSession(
        "cli",
        client,
        sandbox,
        limits=RunLimits(max_turns=args.max_turns, wall_clock_s=args.timeout),
        compact_prompt=args.compact,
    )
    print(f"[workspace] {workspace}")
    print(f"[model]     {args.model} @ {args.base_url}")
    print(f"[task]      {args.task}")
    print("---")
    async for ev in sess.run(args.task):
        if ev.type == "message_delta":
            print(ev.data.get("text", ""), end="", flush=True)
            if ev.data.get("final"):
                print()
        elif ev.type == "tool_call":
            print(f"\n→ {ev.data['name']}({_short(ev.data.get('arguments'))})")
        elif ev.type == "tool_result":
            ok = "ok" if ev.data.get("ok") else "ERR"
            preview = (ev.data.get("result") or "")[:300].replace("\n", " ")
            print(f"  [{ok}] {preview}")
        elif ev.type == "final":
            print("\n---")
            print(f"stop={ev.data.get('stop_reason')} turns={ev.data.get('turns')} tools={ev.data.get('tool_calls')}")
            if ev.data.get("message"):
                print(ev.data["message"])
        elif ev.type == "error":
            print(f"ERROR: {ev.data.get('message')}", file=sys.stderr)
    await client.aclose()
    return 0 if sess.stop_reason == "completed" else 1


def _short(obj, n=80) -> str:
    import json
    s = json.dumps(obj, ensure_ascii=False) if not isinstance(obj, str) else obj
    return s if len(s) <= n else s[:n] + "…"


def cmd_run(args: argparse.Namespace) -> int:
    return asyncio.run(_run_agent(args))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="codex-offline", description="Offline autonomous coding agent")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("serve", help="Start ChatGPT-style web UI")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8080)
    sp.add_argument("--reload", action="store_true")
    sp.set_defaults(func=cmd_serve)

    rp = sub.add_parser("run", help="Run one agent task (CLI)")
    rp.add_argument("task")
    rp.add_argument("--workspace", default="./workspaces/cli")
    rp.add_argument("--base-url", default=os.environ.get("CODEX_BASE_URL", "http://127.0.0.1:11434/v1"))
    rp.add_argument("--model", default=os.environ.get("CODEX_MODEL", "qwen2.5-coder:14b"))
    rp.add_argument("--api-key-env", default="CODEX_API_KEY")
    rp.add_argument("--allow-exec", action="store_true")
    rp.add_argument("--allow-executable", action="append", dest="allow_executable")
    rp.add_argument("--max-turns", type=int, default=30)
    rp.add_argument("--timeout", type=float, default=1200.0)
    rp.add_argument("--compact", action="store_true")
    rp.set_defaults(func=cmd_run)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
