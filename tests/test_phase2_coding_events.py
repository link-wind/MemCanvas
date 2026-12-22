"""Streaming frame compatibility for local coding drivers."""

import json
from typing import Any

import pytest
from memcanvas_server.coding.adapters import (
    AntigravityAdapter,
    ClaudeCodeAdapter,
    CodexAdapter,
    CodingAgentId,
    DshAdapter,
    NormalizedStreamEvent,
    get_coding_adapter,
)


def _events(adapter: Any, *frames: dict[str, Any]) -> list[NormalizedStreamEvent]:
    return [event for frame in frames for event in adapter.parse_line(json.dumps(frame))]


@pytest.mark.parametrize("agent_id", ["claude", "codex", "agy", "dsh"])
def test_literal_stdout_fallback(agent_id: CodingAgentId) -> None:
    (event,) = get_coding_adapter(agent_id).parse_line("Plain output\n")
    assert event.kind == "delta" and event.text == "Plain output\n"


def test_claude_ndjson() -> None:
    session, thinking, call, done, delta, final = _events(
        ClaudeCodeAdapter(),
        {"type": "system", "subtype": "init", "session_id": "claude-session"},
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "thinking", "thinking": "Planning"},
                    {
                        "type": "tool_use",
                        "name": "Read",
                        "id": "u1",
                        "input": {"path": "source.py"},
                    },
                ]
            },
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "u1",
                        "content": "permission denied",
                        "is_error": True,
                    },
                ]
            },
        },
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Finished"}]}},
        {"type": "result", "result": "Finished"},
    )
    assert session.session_id == "claude-session"
    assert thinking.kind == "reasoning" and thinking.text == "Planning"
    assert call.tool_name == "Read" and call.args == {"path": "source.py"}
    assert done.call_id == call.call_id == "u1" and not done.ok
    assert delta.text == final.text == "Finished" and final.final

    retry_session, retry_notice = _events(
        ClaudeCodeAdapter(),
        {
            "type": "system",
            "subtype": "api_retry",
            "attempt": 2,
            "max_retries": 10,
            "error_status": 503,
            "session_id": "claude-session",
        },
    )
    assert retry_session.session_id == "claude-session"
    assert retry_notice.kind == "reasoning"
    assert "2/10" in retry_notice.text and "503" in retry_notice.text


def test_codex_ndjson() -> None:
    session, call, done, changes, mcp, thinking, answer, error = _events(
        CodexAdapter(),
        {"type": "thread.started", "thread_id": "codex-thread"},
        {
            "type": "item.started",
            "item": {
                "type": "command_execution",
                "id": "cmd",
                "command": "pytest",
            },
        },
        {
            "type": "item.completed",
            "item": {
                "type": "command_execution",
                "id": "cmd",
                "command": "pytest",
                "exit_code": 1,
                "aggregated_output": "one failure",
            },
        },
        {
            "type": "item.completed",
            "item": {
                "type": "file_change",
                "id": "diff",
                "changes": [{"path": "source.py"}],
            },
        },
        {
            "type": "item.completed",
            "item": {
                "type": "mcp_tool_call",
                "id": "rpc",
                "tool": "read",
                "server": "local",
                "arguments": {"path": "source.py"},
                "result": {"content": [{"text": "value = 1"}]},
            },
        },
        {"type": "item.completed", "item": {"type": "reasoning", "text": "Inspect source"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Done"}},
        {"type": "turn.failed", "error": {"message": "retry exhausted"}},
    )
    assert session.session_id == "codex-thread"
    assert call.kind == "tool_called" and done.kind == "tool_completed"
    assert call.call_id == done.call_id == "cmd" and not done.ok
    assert done.output == "one failure"
    assert changes.args["changes"][0]["path"] == "source.py"
    assert mcp.tool_name == "local.read" and "value = 1" in mcp.output
    assert thinking.kind == "reasoning" and answer.text == "Done"
    assert error.kind == "error" and error.text == "retry exhausted"


def test_antigravity_and_dsh_ndjson() -> None:
    session, thought, call, done, text, duplicate_session, result = _events(
        AntigravityAdapter(),
        {"event": "init", "conversation_id": "agy-session"},
        {"type": "assistant", "content": [{"type": "thought", "text": "Plan"}]},
        {
            "event": "step_update",
            "step_update": {
                "step_type": "tool",
                "step_index": 2,
                "state": "ACTIVE",
                "tool_name": "view_file",
            },
        },
        {
            "event": "step_update",
            "step_update": {
                "step_type": "tool",
                "step_index": 2,
                "state": "DONE",
                "tool_info": {
                    "name": "view_file",
                    "parameters": {"path": "source.py"},
                    "output": "1",
                },
            },
        },
        {
            "event": "step_update",
            "step_update": {
                "step_type": "agent_response",
                "state": "DONE",
                "text_delta": "Fixed",
            },
        },
        {
            "event": "result",
            "result": {
                "status": "SUCCESS",
                "conversation_id": "agy-session",
                "response": "Fixed",
            },
        },
    )
    assert session.session_id == duplicate_session.session_id == "agy-session"
    assert thought.kind == "reasoning" and text.text == result.text == "Fixed"
    assert call.kind == "tool_called" and done.kind == "tool_completed"
    assert call.call_id == done.call_id == "2" and done.output == "1"
    delta, tool = _events(
        DshAdapter(),
        {"type": "delta", "text": "Updated"},
        {
            "type": "tool_result",
            "name": "patch",
            "output": "ok",
            "call_id": "d1",
        },
    )
    assert delta.text == "Updated" and tool.kind == "tool_completed" and tool.ok
