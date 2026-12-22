"""Provider-reported context usage tests for Codex App Server, ACP/Antigravity and Claude."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from memcanvas_server.app import create_app
from memcanvas_server.coding.context_usage import (
    acp_context_usage,
    claude_context_tokens,
    claude_window_from_result,
    claude_window_hint,
    codex_context_usage,
)
from test_codex_app_server import desk as desk
from test_codex_app_server import wait
from test_local_cli_agents import install


def test_context_usage_parsers_match_orca_semantics():
    # Codex: last.totalTokens + modelContextWindow; omit context when window unknown.
    ev = codex_context_usage(
        {
            "tokenUsage": {
                "last": {"totalTokens": 18_420, "inputTokens": 18_000, "outputTokens": 420},
                "total": {
                    "totalTokens": 55_000,
                    "inputTokens": 50_000,
                    "cachedInputTokens": 4_000,
                    "outputTokens": 1_000,
                },
                "modelContextWindow": 272_000,
            }
        }
    )
    assert ev is not None
    assert (ev.context_tokens, ev.context_window) == (18_420, 272_000)
    assert ev.usage == {
        "input_tokens": 50_000,
        "output_tokens": 1_000,
        "cache_read_input_tokens": 4_000,
    }

    no_window = codex_context_usage({"tokenUsage": {"last": {"totalTokens": 9_000}}})
    assert no_window is None

    # ACP: ignore used==0 seed, parse positive used + size + antigravity turnUsage.
    zero_seed = {"sessionUpdate": "usage_update", "used": 0, "size": 1_048_576}
    assert acp_context_usage(zero_seed) is None
    acp_ev = acp_context_usage(
        {
            "sessionUpdate": "usage_update",
            "used": 16_227,
            "size": 1_048_576,
            "_meta": {
                "antigravity": {
                    "turnUsage": {
                        "inputTokens": 16_225,
                        "outputTokens": 2,
                        "cachedReadTokens": 100,
                        "cachedWriteTokens": 0,
                    }
                }
            },
        }
    )
    assert acp_ev is not None
    assert (acp_ev.context_tokens, acp_ev.context_window) == (16_227, 1_048_576)
    assert acp_ev.usage["input_tokens"] == 16_225 and acp_ev.usage["cache_read_input_tokens"] == 100

    # Claude: explicit [1m] hint, exact init key > canonical base > largest, input+cache only.
    assert claude_window_hint("claude-opus-5-5[1m]") == 1_000_000
    assert claude_window_hint("claude-opus-5-5") is None
    claude_counts = {
        "input_tokens": 10,
        "cache_creation_input_tokens": 20,
        "cache_read_input_tokens": 30,
        "output_tokens": 999,
    }
    assert claude_context_tokens(claude_counts) == 60
    assert claude_context_tokens({"input_tokens": 0, "output_tokens": 5}) is None
    result_frame = {
        "modelUsage": {
            "claude-haiku-4-5": {"contextWindow": 200_000, "canonicalModel": "claude-haiku-4-5"},
            "claude-opus-5-5[1m]": {
                "contextWindow": 1_000_000,
                "canonicalModel": "claude-opus-5-5",
            },
            "claude-opus-5-5": {"contextWindow": 200_000, "canonicalModel": "claude-opus-5-5"},
        }
    }
    assert (
        claude_window_from_result(result_frame, "claude-opus-5-5[1m]", "claude-opus-5-5")
        == 1_000_000
    )
    # Under opusplan (init sonnet[1m], response opus), do not force sonnet's 1M key onto opus.
    opusplan = {
        "modelUsage": {
            "claude-sonnet-5-5[1m]": {
                "contextWindow": 1_000_000,
                "canonicalModel": "claude-sonnet-5-5",
            },
            "claude-opus-5-5": {"contextWindow": 200_000, "canonicalModel": "claude-opus-5-5"},
        }
    }
    assert (
        claude_window_from_result(opusplan, "claude-sonnet-5-5[1m]", "claude-opus-5-5") == 200_000
    )


def test_codex_app_server_streams_and_persists_real_context_window(desk, tmp_path, monkeypatch):
    client, base = desk
    install(
        tmp_path,
        monkeypatch,
        "codex",
        """
def send(**m): print(json.dumps(m), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    method = m.get("method")
    if method == "initialize":
        send(id=m["id"], result={})
    elif method == "thread/start":
        cwd = m["params"]["cwd"]
        send(id=m["id"], result=dict(
            thread=dict(id="th-1", cwd=cwd), cwd=cwd, model="gpt-6.3-astra",
            approvalPolicy=m["params"]["approvalPolicy"], approvalsReviewer="user",
            sandbox=dict(type="readOnly"),
        ))
    elif method == "turn/start":
        send(id=m["id"], result=dict(turn=dict(id="tu-1")))
        send(method="thread/tokenUsage/updated", params=dict(
            threadId="th-1",
            tokenUsage=dict(
                last=dict(totalTokens=24500),
                total=dict(inputTokens=24000, cachedInputTokens=12000, outputTokens=500),
                modelContextWindow=272000,
            ),
        ))
        send(method="item/completed", params=dict(
            threadId="th-1", turnId="tu-1",
            item=dict(id="m1", type="agentMessage", text="Done"),
        ))
        send(method="turn/completed", params=dict(
            threadId="th-1", turn=dict(id="tu-1", status="completed"),
        ))
""",
    )
    res = client.post(
        base + "/coding/runs",
        json=dict(prompt="Hi", coding_agent="codex", permission_mode="read-only"),
    )
    res.raise_for_status()
    path = "/api/agent/runs/" + res.json()["run_id"]
    run = wait(client, path)
    assert run["status"] == "completed", run
    budget = run["cost"]["coding_summary"]["packet_budget"]
    assert budget["context_tokens"] == 24500
    assert budget["context_window"] == 272000
    assert run["cost"]["prompt_tokens"] == 24000
    assert run["cost"]["cache_hit_tokens"] == 12000
    events = [
        json.loads(line[6:])
        for line in client.get(path + "/events").text.splitlines()
        if line.startswith("data: ")
    ]
    assert any(
        e["event_type"] == "coding.context_usage"
        and e["payload"] == {"context_tokens": 24500, "context_window": 272000}
        for e in events
    )


def test_acp_antigravity_streams_and_persists_usage_update(tmp_path, monkeypatch):
    install(
        tmp_path,
        monkeypatch,
        "agy",
        """
def send(**m): print(json.dumps({"jsonrpc": "2.0", **m}), flush=True)
def emit(u): send(method="session/update", params={"sessionId": "agy-1", "update": u})
for line in sys.stdin:
    m = json.loads(line)
    method = m.get("method")
    if method == "initialize":
        send(id=m["id"], result={"protocolVersion": 1})
    elif method == "session/new":
        send(id=m["id"], result={"sessionId": "agy-1", "configOptions": []})
    elif method == "session/prompt":
        emit({"sessionUpdate": "usage_update", "used": 0, "size": 1048576})
        emit({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "OK"}})
        emit({
            "sessionUpdate": "usage_update",
            "used": 16227,
            "size": 1048576,
            "_meta": {"antigravity": {"turnUsage": {
                "inputTokens": 16225, "outputTokens": 2, "cachedReadTokens": 500,
            }}},
        })
        send(id=m["id"], result={"stopReason": "end_turn"})
""",
    )
    with TestClient(create_app(tmp_path / "ws", auto_seed_demo=False)) as client:
        cid = client.post("/api/canvases", json={"title": "Test"}).json()["id"]
        res = client.post(
            f"/api/canvases/{cid}/coding/runs",
            json=dict(
                prompt="Hi",
                coding_agent="agy",
                transport="acp",
                permission_mode="read-only",
                model="gemini-4-carbon",
            ),
        )
        res.raise_for_status()
        path = "/api/agent/runs/" + res.json()["run_id"]
        run = wait(client, path)
        assert run["status"] == "completed", run
        summary = run["cost"]["coding_summary"]
        assert summary["resolved_model"] == "gemini-4-carbon"
        assert summary["packet_budget"]["context_tokens"] == 16227
        assert summary["packet_budget"]["context_window"] == 1048576
        assert run["cost"]["prompt_tokens"] == 16225
        assert run["cost"]["completion_tokens"] == 2
        assert run["cost"]["cache_hit_tokens"] == 500
        events = [
            json.loads(line[6:])
            for line in client.get(path + "/events").text.splitlines()
            if line.startswith("data: ")
        ]
        assert any(
            e["event_type"] == "coding.context_usage"
            and e["payload"] == {"context_tokens": 16227, "context_window": 1048576}
            for e in events
        )


def test_claude_ignores_subagent_usage_and_matches_1m_window(desk, tmp_path, monkeypatch):
    client, base = desk
    install(
        tmp_path,
        monkeypatch,
        "claude",
        """
def send(**m): print(json.dumps(m), flush=True)
init = json.loads(input())
send(type="system", subtype="init", session_id="cl-1", model="claude-opus-5-5[1m]")
ok = dict(request_id=init["request_id"], subtype="success", response={})
send(type="control_response", response=ok)
json.loads(input())
send(type="assistant", parent_tool_use_id="sub-1", message=dict(
    model="claude-haiku-4-5", content=[], usage=dict(input_tokens=99999, output_tokens=10),
))
root_usage = dict(
    input_tokens=1200, cache_read_input_tokens=40000,
    cache_creation_input_tokens=800, output_tokens=50,
)
send(type="assistant", message=dict(
    model="claude-opus-5-5", content=[dict(type="text", text="OK")], usage=root_usage,
))
send(type="result", result="OK", session_id="cl-1",
    usage=dict(input_tokens=5000, output_tokens=60),
    modelUsage={
        "claude-haiku-4-5": dict(contextWindow=200000, canonicalModel="claude-haiku-4-5"),
        "claude-opus-5-5[1m]": dict(contextWindow=1000000, canonicalModel="claude-opus-5-5"),
    })
""",
    )
    res = client.post(
        base + "/coding/runs",
        json=dict(prompt="Hi", coding_agent="claude", permission_mode="read-only"),
    )
    res.raise_for_status()
    path = "/api/agent/runs/" + res.json()["run_id"]
    run = wait(client, path)
    assert run["status"] == "completed", run
    budget = run["cost"]["coding_summary"]["packet_budget"]
    assert budget["context_tokens"] == 42000
    assert budget["context_window"] == 1000000
