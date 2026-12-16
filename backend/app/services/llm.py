from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.config import get_settings


class LLMError(RuntimeError):
    """Raised when local llama-chat server fails or returns an invalid payload."""


@dataclass(frozen=True, slots=True)
class LLMToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class LLMCompletion:
    content: str
    tool_calls: list[LLMToolCall] = field(default_factory=list)


class ChatLLMClient(Protocol):
    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.1,
    ) -> LLMCompletion:
        """Run one chat completion turn against the local llama-server."""
        ...


class LlamaServerChatClient:
    """100% local chat/tool-calling client targeting llama.cpp (`llama-server --jinja`)."""

    def __init__(self, base_url: str, *, timeout: float = 90.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.1,
    ) -> LLMCompletion:
        payload: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        async with httpx.AsyncClient(base_url=self._base_url, timeout=self._timeout) as client:
            try:
                response = await client.post("/v1/chat/completions", json=payload)
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise LLMError(f"Local llama-chat request failed: {exc}") from exc

        body = response.json()
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMError("Local llama-chat returned no choices")

        message = choices[0].get("message", {})
        content = message.get("content") or ""
        raw_tool_calls = message.get("tool_calls") or []

        tool_calls: list[LLMToolCall] = []
        for idx, tc in enumerate(raw_tool_calls):
            fn = tc.get("function", {})
            name = str(fn.get("name", ""))
            raw_args = fn.get("arguments", "{}")
            parsed_args: dict[str, Any]
            if isinstance(raw_args, str):
                try:
                    loaded = json.loads(raw_args) if raw_args.strip() else {}
                    parsed_args = loaded if isinstance(loaded, dict) else {}
                except json.JSONDecodeError:
                    parsed_args = {}
            elif isinstance(raw_args, dict):
                parsed_args = raw_args
            else:
                parsed_args = {}

            tool_calls.append(
                LLMToolCall(
                    id=str(tc.get("id") or f"call_{idx}"),
                    name=name,
                    arguments=parsed_args,
                )
            )

        return LLMCompletion(content=str(content), tool_calls=tool_calls)


def get_chat_llm_client() -> ChatLLMClient:
    settings = get_settings()
    return LlamaServerChatClient(
        base_url=settings.llama_chat_url,
        timeout=settings.chat_timeout_seconds,
    )
