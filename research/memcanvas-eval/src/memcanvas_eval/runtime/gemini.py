from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from memcanvas_eval.runtime.protocol import ToolSpec

from .llm import ChatMessage, LLMResponse, ToolCall, _safe_parse_tool_args
from .native import _append_tool_result, _NativeProvider

_GEMINI_SCHEMA_FIELDS = frozenset(
    {
        "type",
        "format",
        "title",
        "description",
        "nullable",
        "enum",
        "items",
        "maxItems",
        "minItems",
        "properties",
        "required",
        "minProperties",
        "maxProperties",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "pattern",
        "example",
        "anyOf",
        "propertyOrdering",
        "default",
    }
)


def _gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for field, value in schema.items():
        if field not in _GEMINI_SCHEMA_FIELDS:
            continue
        if field == "properties" and isinstance(value, dict):
            result[field] = {
                name: _gemini_schema(child) if isinstance(child, dict) else {}
                for name, child in value.items()
            }
        elif field == "items" and isinstance(value, dict):
            result[field] = _gemini_schema(value)
        elif field == "anyOf" and isinstance(value, list):
            result[field] = [_gemini_schema(child) for child in value if isinstance(child, dict)]
        else:
            result[field] = value
    return result


def _gemini_tool_result(content: str) -> dict[str, Any]:
    try:
        value = json.loads(content)
    except json.JSONDecodeError:
        value = None
    return value if isinstance(value, dict) else {"result": content}


class GeminiProvider(_NativeProvider):
    """Gemini generateContent API adapter."""

    _api_key_env = "GEMINI_API_KEY"
    _base_url_env = "GEMINI_BASE_URL"
    _default_base_url = "https://generativelanguage.googleapis.com/v1beta"

    def _request_url(self) -> str:
        model = quote(self.model.removeprefix("models/"), safe="")
        method = "generateContent"
        return f"{self.base_url}/models/{model}:{method}"

    def _request_headers(self) -> dict[str, str]:
        headers = super()._request_headers()
        if self.api_key:
            headers["x-goog-api-key"] = self.api_key
        return headers

    def _build_payload(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_output_tokens: int | None,
    ) -> dict[str, Any]:
        systems: list[dict[str, str]] = []
        turns: list[dict[str, Any]] = []
        call_names: dict[str, str] = {}
        previous_role = None
        for message in messages:
            if message.role == "system":
                if message.content:
                    systems.append({"text": message.content})
                continue
            if message.role == "tool":
                name = message.name or call_names.get(message.tool_call_id or "", "")
                _append_tool_result(
                    turns,
                    "parts",
                    {
                        "functionResponse": {
                            "name": name or message.tool_call_id or "call_0",
                            "response": _gemini_tool_result(message.content),
                        },
                    },
                    previous_role == "tool",
                )
            else:
                parts: list[dict[str, Any]] = []
                if message.content:
                    parts.append({"text": message.content})
                role = "user" if message.role == "user" else "model"
                if role == "user":
                    parts.extend(
                        {
                            "inlineData": {"mimeType": image.mime_type, "data": image.data_base64},
                        }
                        for image in message.images
                    )
                else:
                    for call in message.tool_calls:
                        call_names[call.id] = call.name
                        part = {"functionCall": {"name": call.name, "args": call.arguments}}
                        if call.thought_signature:
                            part["thoughtSignature"] = call.thought_signature
                        parts.append(part)
                if parts:
                    turns.append({"role": role, "parts": parts})
                else:
                    continue
            previous_role = message.role

        generation: dict[str, Any] = {"temperature": temperature}
        limit = max_output_tokens if max_output_tokens is not None else self.max_output_tokens
        if limit is not None:
            generation["maxOutputTokens"] = limit
        payload: dict[str, Any] = {"contents": turns, "generationConfig": generation}
        if systems:
            payload["systemInstruction"] = {"parts": systems}
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": _gemini_schema(tool.parameters_schema),
                        }
                        for tool in tools
                    ]
                }
            ]
        return payload

    @staticmethod
    def _parts(raw: dict[str, Any]) -> list[dict[str, Any]]:
        candidates = raw.get("candidates") or []
        if not candidates:
            return []
        return (candidates[0].get("content") or {}).get("parts") or []

    def _parse_response(self, raw: dict[str, Any], latency_ms: float) -> LLMResponse:
        return self._response(self._parts(raw), raw.get("usageMetadata") or {}, latency_ms)

    @staticmethod
    def _response(
        parts: list[dict[str, Any]], usage: dict[str, Any], latency_ms: float
    ) -> LLMResponse:
        text: list[str] = []
        thinking: list[str] = []
        calls: list[ToolCall] = []
        for part in parts:
            if part.get("text"):
                (thinking if part.get("thought") else text).append(part["text"])
            call = part.get("functionCall")
            if call and call.get("name"):
                calls.append(
                    ToolCall(
                        id=call.get("id") or f"call_{len(calls)}",
                        name=call["name"],
                        arguments=_safe_parse_tool_args(call.get("args")),
                        thought_signature=part.get("thoughtSignature"),
                    )
                )
        thoughts = int(usage.get("thoughtsTokenCount") or 0)
        return LLMResponse(
            content="".join(text),
            reasoning_content="".join(thinking) or None,
            tool_calls=calls,
            prompt_tokens=int(usage.get("promptTokenCount") or 0),
            cache_hit_tokens=int(usage.get("cachedContentTokenCount") or 0),
            completion_tokens=int(usage.get("candidatesTokenCount") or 0) + thoughts,
            reasoning_tokens=thoughts,
            usage_estimated="promptTokenCount" not in usage,
            latency_ms=latency_ms,
        )
