"""FastAPI application: ChatGPT-style REST + WebSocket agent interface."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.agent.runner import AgentSession, RunLimits, SessionManager
from backend.models.client import LLMClient
from backend.sandbox.workspace import WorkspaceSandbox

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
WORKSPACES = ROOT / "workspaces"
CONFIG_PATH = ROOT / "config" / "config.yaml"

app = FastAPI(title="Codex Offline", version="0.1.0")
sessions = SessionManager()

# Default config (overridden by config.yaml if present)
DEFAULTS = {
    "base_url": "http://127.0.0.1:11434/v1",
    "model": "qwen2.5-coder:14b",
    "api_key_env": "CODEX_API_KEY",
    "allow_exec": True,
    "allowed_executables": [
        "python", "python3", "pip", "pytest", "node", "npm", "npx",
        "git", "cargo", "go", "make", "bash", "sh", "ls", "cat", "echo",
        "rg", "grep", "find", "mkdir", "touch", "rm", "cp", "mv",
    ],
    "max_turns": 30,
    "workspace_root": str(WORKSPACES),
}


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            import yaml
            with open(CONFIG_PATH) as f:
                user = yaml.safe_load(f) or {}
            cfg.update(user.get("llm", {}))
            cfg.update({k: v for k, v in user.items() if k in DEFAULTS})
        except Exception:
            pass
    return cfg


def ensure_workspace(name: Optional[str] = None) -> Path:
    WORKSPACES.mkdir(parents=True, exist_ok=True)
    wid = name or f"ws-{uuid.uuid4().hex[:8]}"
    path = WORKSPACES / wid
    path.mkdir(parents=True, exist_ok=True)
    return path


# ── REST models ──────────────────────────────────────────────────────────────

class NewSessionRequest(BaseModel):
    title: str = "New session"
    workspace: Optional[str] = None
    model: Optional[str] = None
    allow_exec: Optional[bool] = None


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    workspace: Optional[str] = None
    model: Optional[str] = None
    allow_exec: Optional[bool] = None
    compact_prompt: bool = False


class KillRequest(BaseModel):
    session_id: str


# ── Routes ───────────────────────────────────────────────────────────────────

@app.get("/")
async def index():
    index_path = FRONTEND / "templates" / "index.html"
    if index_path.exists():
        return HTMLResponse(index_path.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>Codex Offline</h1><p>Frontend not found.</p>")


@app.get("/api/health")
async def health():
    return {"status": "ok", "version": "0.1.0"}


@app.get("/api/config")
async def get_config():
    cfg = load_config()
    # Never expose secrets
    return {
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "allow_exec": cfg["allow_exec"],
        "max_turns": cfg["max_turns"],
    }


@app.post("/api/sessions")
async def create_session(req: NewSessionRequest):
    cfg = load_config()
    ws = ensure_workspace(req.workspace)
    client = LLMClient(
        base_url=cfg["base_url"],
        model=req.model or cfg["model"],
        api_key_env=cfg["api_key_env"],
    )
    sandbox = WorkspaceSandbox(
        str(ws),
        allow_exec=req.allow_exec if req.allow_exec is not None else cfg["allow_exec"],
        allowed_executables=cfg.get("allowed_executables"),
    )
    sess = await sessions.create(
        client, sandbox, limits=RunLimits(max_turns=cfg["max_turns"])
    )
    return {
        "session_id": sess.session_id,
        "workspace": str(ws),
        "title": req.title,
    }


@app.get("/api/sessions")
async def list_sessions():
    return {"sessions": sessions.list_ids()}


@app.post("/api/kill")
async def kill_session(req: KillRequest):
    ok = await sessions.kill(req.session_id)
    if not ok:
        raise HTTPException(404, "session not found")
    return {"killed": True, "session_id": req.session_id}


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    await sessions.kill(session_id)
    await sessions.remove(session_id)
    return {"deleted": True}


@app.websocket("/ws/chat")
async def ws_chat(websocket: WebSocket):
    """Main agent WebSocket: send {message, session_id?} and receive AgentEvents."""
    await websocket.accept()
    cfg = load_config()
    current: Optional[AgentSession] = None
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "data": {"message": "invalid JSON"}})
                continue

            msg_type = data.get("type", "chat")
            if msg_type == "kill":
                sid = data.get("session_id")
                if sid:
                    await sessions.kill(sid)
                await websocket.send_json({"type": "status", "data": {"stop_reason": "cancelled"}})
                continue

            user_msg = data.get("message") or data.get("content") or ""
            if not user_msg.strip():
                await websocket.send_json({"type": "error", "data": {"message": "empty message"}})
                continue

            sid = data.get("session_id")
            if sid and sessions.get(sid):
                current = sessions.get(sid)
            else:
                ws = ensure_workspace(data.get("workspace"))
                client = LLMClient(
                    base_url=cfg["base_url"],
                    model=data.get("model") or cfg["model"],
                    api_key_env=cfg["api_key_env"],
                )
                sandbox = WorkspaceSandbox(
                    str(ws),
                    allow_exec=data.get("allow_exec", cfg["allow_exec"]),
                    allowed_executables=cfg.get("allowed_executables"),
                )
                current = await sessions.create(
                    client,
                    sandbox,
                    limits=RunLimits(max_turns=cfg["max_turns"]),
                    compact_prompt=bool(data.get("compact_prompt")),
                    session_id=sid,
                )
                await websocket.send_json({
                    "type": "session",
                    "data": {"session_id": current.session_id, "workspace": str(ws)},
                })

            assert current is not None
            async for event in current.run(user_msg):
                await websocket.send_json({"type": event.type, "data": event.data})
                if event.type in ("final", "error") and event.data.get("stop_reason") in (
                    "cancelled", "provider_error", "timeout"
                ):
                    break

    except WebSocketDisconnect:
        if current:
            current.cancel()
    except Exception as e:
        try:
            await websocket.send_json({"type": "error", "data": {"message": str(e)[:300]}})
        except Exception:
            pass


# Static assets
static_dir = FRONTEND / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
