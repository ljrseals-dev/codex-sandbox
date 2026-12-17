"""OpenAI-compatible Chat Completions + Responses client (stdlib + httpx).

Works offline with Ollama, LM Studio, vLLM, llama.cpp server, etc.
"""

from __future__ import annotations

import json
import os
from typing import Any, AsyncIterator, Optional

import httpx

from backend.sandbox.workspace import TOOL_SCHEMAS


class ProviderError(RuntimeError):
    """Provider / transport failure. Messages never contain raw API keys."""


class LLMClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434/v1",
        model: str = "qwen2.5-coder:14b",
        api_key_env: str = "CODEX_API_KEY",
        api_key: Optional[str] = None,
        timeout: float = 180.0,
        protocol: str = "chat",  # "chat" | "responses"
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key or os.environ.get(api_key_env, "ollama")
        self.timeout = timeout
        self.protocol = protocol
        self._client = httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: Optional[list] = None,
        temperature: float = 0.2,
        stream: bool = False,
    ) -> dict[str, Any]:
        """One non-streaming chat completion. Returns the full response dict."""
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        url = f"{self.base_url}/chat/completions"
        try:
            r = await self._client.post(url, headers=self._headers(), json=payload)
        except httpx.RequestError as e:
            raise ProviderError(f"transport failure: {type(e).__name__}") from None
        try:
            data = r.json()
        except Exception:
            raise ProviderError(f"HTTP {r.status_code}: non-JSON response") from None
        if r.status_code >= 400:
            err = data.get("error") if isinstance(data, dict) else None
            msg = err.get("message") if isinstance(err, dict) else str(err or data)[:300]
            safe = str(msg).replace(self.api_key or "", "***")
            raise ProviderError(f"HTTP {r.status_code}: {safe}")
        return data

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: Optional[list] = None,
        temperature: float = 0.2,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream chat completion deltas."""
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        url = f"{self.base_url}/chat/completions"
        try:
            async with self._client.stream(
                "POST", url, headers=self._headers(), json=payload
            ) as r:
                if r.status_code >= 400:
                    body = await r.aread()
                    raise ProviderError(f"HTTP {r.status_code}: {body[:300]!r}")
                async for line in r.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        yield json.loads(data)
                    except json.JSONDecodeError:
                        continue
        except httpx.RequestError as e:
            raise ProviderError(f"transport failure: {type(e).__name__}") from None


def tool_schemas_for_chat() -> list[dict]:
    """Return tools in the OpenAI Chat Completions format."""
    return TOOL_SCHEMAS
