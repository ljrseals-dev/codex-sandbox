"""Codex-style autonomous agent loop with streaming hooks and kill support."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Optional

from backend.models.client import LLMClient, ProviderError, tool_schemas_for_chat
from backend.prompts.master_system import get_system_prompt
from backend.sandbox.workspace import WorkspaceSandbox


@dataclass
class RunLimits:
    max_turns: int = 30
    max_tool_calls: int = 120
    wall_clock_s: float = 1200.0


@dataclass
class AgentEvent:
    type: str  # turn_start | message_delta | tool_call | tool_result | final | error | status
    data: dict[str, Any] = field(default_factory=dict)


class AgentSession:
    """One killable agent run tied to a workspace."""

    def __init__(
        self,
        session_id: str,
        client: LLMClient,
        sandbox: WorkspaceSandbox,
        limits: Optional[RunLimits] = None,
        compact_prompt: bool = False,
    ):
        self.session_id = session_id
        self.client = client
        self.sandbox = sandbox
        self.limits = limits or RunLimits()
        self.system = get_system_prompt(compact=compact_prompt)
        self._cancelled = asyncio.Event()
        self._task: Optional[asyncio.Task] = None
        self.messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system}
        ]
        self.transcript: list[dict] = []
        self.turns = 0
        self.tool_calls = 0
        self.final_message = ""
        self.stop_reason = "not_started"

    def cancel(self) -> None:
        self._cancelled.set()
        if self._task and not self._task.done():
            self._task.cancel()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    async def run(self, user_task: str) -> AsyncIterator[AgentEvent]:
        """Execute the agent loop, yielding events for the UI."""
        self.messages.append({"role": "user", "content": user_task})
        deadline = time.monotonic() + self.limits.wall_clock_s
        tools = tool_schemas_for_chat()
        self.stop_reason = "max_turns"

        while self.turns < self.limits.max_turns:
            if self.cancelled:
                self.stop_reason = "cancelled"
                yield AgentEvent("status", {"stop_reason": "cancelled"})
                break
            if time.monotonic() >= deadline:
                self.stop_reason = "timeout"
                yield AgentEvent("status", {"stop_reason": "timeout"})
                break

            self.turns += 1
            yield AgentEvent("turn_start", {"turn": self.turns})

            try:
                resp = await self.client.chat(self.messages, tools=tools)
            except ProviderError as e:
                self.stop_reason = "provider_error"
                yield AgentEvent("error", {"message": str(e)})
                break
            except asyncio.CancelledError:
                self.stop_reason = "cancelled"
                yield AgentEvent("status", {"stop_reason": "cancelled"})
                break

            choice = (resp.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            content = msg.get("content") or ""
            tool_calls = msg.get("tool_calls") or []

            # Record assistant message (with tool_calls if any)
            assistant_entry: dict[str, Any] = {"role": "assistant", "content": content or None}
            if tool_calls:
                assistant_entry["tool_calls"] = tool_calls
            self.messages.append(assistant_entry)

            if content:
                yield AgentEvent("message_delta", {"text": content, "final": not tool_calls})

            if not tool_calls:
                self.final_message = content.strip()
                self.stop_reason = "completed" if self.final_message else "empty_response"
                yield AgentEvent("final", {
                    "message": self.final_message,
                    "stop_reason": self.stop_reason,
                    "turns": self.turns,
                    "tool_calls": self.tool_calls,
                })
                break

            # Execute tool calls sequentially
            for tc in tool_calls:
                if self.cancelled:
                    self.stop_reason = "cancelled"
                    break
                if self.tool_calls >= self.limits.max_tool_calls:
                    self.stop_reason = "max_tool_calls"
                    break

                self.tool_calls += 1
                tc_id = tc.get("id") or f"call_{self.tool_calls}"
                fn = tc.get("function") or {}
                name = fn.get("name") or ""
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                    if not isinstance(args, dict):
                        raise ValueError("args not object")
                except (json.JSONDecodeError, ValueError):
                    args = {}
                    ok, out = False, "ERROR: arguments must be a JSON object"
                else:
                    ok, out = self.sandbox.execute(name, args)

                self.transcript.append({
                    "turn": self.turns,
                    "name": name,
                    "arguments": args,
                    "ok": ok,
                    "result_preview": out[:2000],
                })
                yield AgentEvent("tool_call", {
                    "id": tc_id,
                    "name": name,
                    "arguments": args,
                })
                yield AgentEvent("tool_result", {
                    "id": tc_id,
                    "name": name,
                    "ok": ok,
                    "result": out[:8000],
                })

                # Append tool result for next model turn
                self.messages.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": out,
                })

            if self.stop_reason in ("cancelled", "max_tool_calls"):
                yield AgentEvent("status", {"stop_reason": self.stop_reason})
                break
        else:
            yield AgentEvent("status", {"stop_reason": "max_turns"})

        if self.stop_reason not in ("completed",):
            yield AgentEvent("final", {
                "message": self.final_message,
                "stop_reason": self.stop_reason,
                "turns": self.turns,
                "tool_calls": self.tool_calls,
            })


class SessionManager:
    """In-memory registry of active agent sessions (killable)."""

    def __init__(self):
        self._sessions: dict[str, AgentSession] = {}
        self._lock = asyncio.Lock()

    async def create(
        self,
        client: LLMClient,
        sandbox: WorkspaceSandbox,
        limits: Optional[RunLimits] = None,
        compact_prompt: bool = False,
        session_id: Optional[str] = None,
    ) -> AgentSession:
        sid = session_id or f"s-{uuid.uuid4().hex[:10]}"
        sess = AgentSession(sid, client, sandbox, limits, compact_prompt)
        async with self._lock:
            self._sessions[sid] = sess
        return sess

    def get(self, session_id: str) -> Optional[AgentSession]:
        return self._sessions.get(session_id)

    async def kill(self, session_id: str) -> bool:
        sess = self._sessions.get(session_id)
        if not sess:
            return False
        sess.cancel()
        return True

    async def remove(self, session_id: str) -> None:
        async with self._lock:
            self._sessions.pop(session_id, None)

    def list_ids(self) -> list[str]:
        return list(self._sessions.keys())
