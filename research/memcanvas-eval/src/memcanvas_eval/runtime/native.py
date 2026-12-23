from __future__ import annotations

from pathlib import Path
from typing import Any

from memcanvas.atomic_files import atomic_write_text

from memcanvas_eval.runtime.protocol import ToolSpec

from .llm import ChatMessage, LLMResponse, ToolCall, _HTTPProvider, _safe_parse_tool_args


class _NativeProvider(_HTTPProvider):
    def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
        max_output_tokens: int | None = None,
    ) -> LLMResponse:
        payload = self._build_payload(messages, tools, temperature, max_output_tokens)
        cache_file = self._cache_path({"url": self._request_url(), "request": payload})
        cached = self._cached_response(cache_file)
        if cached is not None:
            return cached
        raw, latency_ms = self._post_with_retries(payload)
        response = self._parse_response(raw, latency_ms)
        if cache_file is not None:
            atomic_write_text(cache_file, response.model_dump_json(indent=2))
        return response

    def _build_payload(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_output_tokens: int | None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _parse_response(self, raw: dict[str, Any], latency_ms: float) -> LLMResponse:
        raise NotImplementedError


def _append_tool_result(
    turns: list[dict[str, Any]], block_key: str, block: dict[str, Any], grouped: bool
) -> None:
    if grouped:
        turns[-1][block_key].append(block)
    else:
        turns.append({"role": "user", block_key: [block]})


class AnthropicProvider(_NativeProvider):
    """Anthropic Messages API adapter with explicit prompt-cache breakpoints."""

    _api_key_env = "ANTHROPIC_API_KEY"
    _base_url_env = "ANTHROPIC_BASE_URL"
    _default_base_url = "https://api.anthropic.com/v1"

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        reasoning_effort: str | None = None,
        extra_headers: dict[str, str] | None = None,
        cache_dir: str | Path | None = None,
        timeout_seconds: float = 120.0,
        max_retries: int = 3,
        retry_backoff_seconds: float = 1.0,
        max_output_tokens: int | None = None,
        enable_prompt_caching: bool = True,
    ) -> None:
        super().__init__(
            model=model,
            api_key=api_key,
            base_url=base_url,
            reasoning_effort=reasoning_effort,
            extra_headers=extra_headers,
            cache_dir=cache_dir,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
            max_output_tokens=max_output_tokens,
        )
        self.enable_prompt_caching = enable_prompt_caching

    def _request_url(self) -> str:
        return f"{self.base_url}/messages"

    def _request_headers(self) -> dict[str, str]:
        headers = super()._request_headers()
        headers["anthropic-version"] = "2023-06-01"
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    def _build_payload(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_output_tokens: int | None,
    ) -> dict[str, Any]:
        systems: list[dict[str, Any]] = []
        turns: list[dict[str, Any]] = []
        static_system: dict[str, Any] | None = None
        static_prefix = True
        previous_role = None
        for message in messages:
            if message.role == "system":
                if message.content:
                    block = {"type": "text", "text": message.content}
                    systems.append(block)
                    static_prefix = static_prefix and message.cacheable_system
                    if static_prefix:
                        static_system = block
                continue
            if message.role == "tool":
                _append_tool_result(
                    turns,
                    "content",
                    {
                        "type": "tool_result",
                        "tool_use_id": message.tool_call_id or "call_0",
                        "content": message.content,
                    },
                    previous_role == "tool",
                )
            else:
                blocks: list[dict[str, Any]] = []
                if message.content:
                    blocks.append({"type": "text", "text": message.content})
                if message.role == "user":
                    blocks.extend(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": image.mime_type,
                                "data": image.data_base64,
                            },
                        }
                        for image in message.images
                    )
                else:
                    blocks.extend(
                        {
                            "type": "tool_use",
                            "id": call.id,
                            "name": call.name,
                            "input": call.arguments,
                        }
                        for call in message.tool_calls
                    )
                if blocks:
                    turns.append({"role": message.role, "content": blocks})
                else:
                    continue
            previous_role = message.role

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": turns,
            "max_tokens": max_output_tokens or self.max_output_tokens or 4096,
            "temperature": temperature,
        }
        if systems:
            if self.enable_prompt_caching and static_system is not None:
                static_system["cache_control"] = {"type": "ephemeral"}
            payload["system"] = systems
        if tools:
            declarations = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.parameters_schema,
                }
                for tool in tools
            ]
            if self.enable_prompt_caching:
                declarations[-1]["cache_control"] = {"type": "ephemeral"}
            payload.update(tools=declarations, tool_choice={"type": "auto"})
        return payload

    def _parse_response(self, raw: dict[str, Any], latency_ms: float) -> LLMResponse:
        text: list[str] = []
        thinking: list[str] = []
        calls: list[ToolCall] = []
        for block in raw.get("content") or []:
            match block.get("type"):
                case "text":
                    text.append(block.get("text") or "")
                case "thinking":
                    thinking.append(block.get("thinking") or "")
                case "tool_use":
                    calls.append(
                        ToolCall(
                            id=block.get("id") or f"call_{len(calls)}",
                            name=block["name"],
                            arguments=_safe_parse_tool_args(block.get("input")),
                        )
                    )
        usage = raw.get("usage") or {}
        cache_read = int(usage.get("cache_read_input_tokens") or 0)
        cache_create = int(usage.get("cache_creation_input_tokens") or 0)
        input_tokens = int(usage.get("input_tokens") or 0)
        return LLMResponse(
            content="".join(text),
            reasoning_content="".join(thinking) or None,
            tool_calls=calls,
            prompt_tokens=input_tokens + cache_read + cache_create,
            cache_hit_tokens=cache_read,
            completion_tokens=int(usage.get("output_tokens") or 0),
            usage_estimated=not {"input_tokens", "output_tokens"} <= usage.keys(),
            latency_ms=latency_ms,
        )
