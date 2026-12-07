"""Integration tests for FastAPI SSE streaming, HITL approve/cancel, OTLP, and search."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from memcanvas.runtime import ChatMessage, LLMResponse, ToolCall, ToolSpec
from memcanvas_server import create_app


class _MockServerProvider:
    model = "mock-agent-v1"

    def __init__(self, turns: list[LLMResponse]) -> None:
        self._turns = list(turns)
        self._idx = 0

    def generate(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        temperature: float = 0.0,
    ) -> LLMResponse:
        resp = self._turns[min(self._idx, len(self._turns) - 1)]
        self._idx += 1
        return resp


def test_fastapi_sse_stream_persisted_runs_and_otlp_export(tmp_path: Path) -> None:
    app = create_app(tmp_path / "ws_stream", auth_token=None, auto_seed_demo=True)
    mock_provider = _MockServerProvider(
        [
            LLMResponse(
                content="Grounded recommendation [d_vortex].",
                prompt_tokens=150,
                completion_tokens=25,
            )
        ]
    )
    orig_resolve = app.state.memcanvas.gateway.resolve

    def _fake_resolve(*args: Any, **kwargs: Any) -> tuple[Any, Any]:
        from memcanvas.runtime.gateway import ModelPricing, ModelProfile

        return mock_provider, ModelProfile(
            alias="mock-agent-v1",
            model_id="mock-agent-v1",
            provider="magpie",
            pricing=ModelPricing(input_per_1m=0.5, output_per_1m=1.5),
        )

    app.state.memcanvas.gateway.resolve = _fake_resolve
    try:
        with TestClient(app) as client:
            with client.stream(
                "POST",
                "/api/canvases/comp_retrieval_proposal/agent/stream",
                json={
                    "prompt": "Summarize the retrieval decision",
                    "model": "mock-agent-v1",
                    "working_budget": 400,
                },
            ) as resp:
                assert resp.status_code == 200
                events: list[dict[str, Any]] = []
                for line in resp.iter_lines():
                    if line.startswith("data:"):
                        events.append(json.loads(line[5:].strip()))

            types = [e["event_type"] for e in events]
            assert "run.started" in types
            assert "llm.delta" in types
            assert types[-1] == "run.completed"
            run_id = events[0]["run_id"]

            # Persisted run appears in history and exports standard OTLP trace.
            runs = client.get("/api/canvases/comp_retrieval_proposal/agent/runs").json()
            assert any(r["id"] == run_id and r["status"] == "completed" for r in runs)

            detail = client.get(f"/api/agent/runs/{run_id}").json()
            assert detail["run"]["id"] == run_id
            assert len(detail["spans"]) >= 2

            otlp = client.get(f"/api/agent/runs/{run_id}/otlp").json()
            assert len(otlp["resourceSpans"][0]["scopeSpans"][0]["spans"]) >= 3

            # Corpus search supports explicit fts mode cleanly.
            search_res = client.post(
                "/api/corpus/search",
                json={"query": "HeliosIndex", "mode": "fts", "limit": 5},
            )
            assert search_res.status_code == 200
            assert search_res.json()["mode"] == "fts"
    finally:
        app.state.memcanvas.gateway.resolve = orig_resolve


def test_fastapi_async_run_hitl_approval_flow(tmp_path: Path) -> None:
    app = create_app(tmp_path / "ws_hitl", auth_token=None, auto_seed_demo=True)
    current_rev = app.state.memcanvas.workspace.store.get_canvas(
        "comp_retrieval_proposal"
    ).working_rev
    mock_provider = _MockServerProvider(
        [
            LLMResponse(
                content="Proposing a node update.",
                tool_calls=[
                    ToolCall(
                        id="tc_1",
                        name="mutate_graph",
                        arguments={
                            "canvas_id": "comp_retrieval_proposal",
                            "expected_rev": current_rev,
                            "upsert_nodes": [{
                                "kind": "decision",
                                "title": "HITL Approved Decision",
                                "content": "Verified by human reviewer",
                            }],
                        },
                    )
                ],
                prompt_tokens=100,
                completion_tokens=20,
            ),
            LLMResponse(
                content="Node written after approval.",
                prompt_tokens=110,
                completion_tokens=15,
            ),
        ]
    )

    def _fake_resolve(*args: Any, **kwargs: Any) -> tuple[Any, Any]:
        from memcanvas.runtime.gateway import ModelPricing, ModelProfile

        return mock_provider, ModelProfile(
            alias="mock-agent-v1",
            model_id="mock-agent-v1",
            provider="magpie",
            pricing=ModelPricing(),
        )

    app.state.memcanvas.gateway.resolve = _fake_resolve

    with TestClient(app) as client:
        start_resp = client.post(
            "/api/canvases/comp_retrieval_proposal/agent/runs",
            json={
                "prompt": "Add a decision node",
                "model": "mock-agent-v1",
                "require_approval_for": ["mutate_graph"],
            },
        )
        assert start_resp.status_code == 200
        run_id = start_resp.json()["run_id"]

        # Wait briefly for run to pause at HITL approval gate.
        approval_id = None
        for _ in range(30):
            det = client.get(f"/api/agent/runs/{run_id}").json()
            pending = det["pending_approvals"]
            if pending:
                approval_id = pending[0]["approval_id"]
                break
            time.sleep(0.05)

        assert approval_id is not None

        approve_resp = client.post(
            f"/api/agent/runs/{run_id}/approve",
            json={"approval_id": approval_id, "approved": True, "reason": "Looks good"},
        )
        assert approve_resp.status_code == 200

        # Wait for run completion after approval.
        status = "running"
        for _ in range(30):
            det = client.get(f"/api/agent/runs/{run_id}").json()
            status = det["run"]["status"]
            if status == "completed":
                break
            time.sleep(0.05)

        assert status == "completed"
        cvs = client.get("/api/canvases/comp_retrieval_proposal").json()
        assert any(n["title"] == "HITL Approved Decision" for n in cvs["nodes"])
        assert asyncio is not None
