"""Integration tests for FastAPI SSE streaming, HITL approve/cancel, OTLP, and search."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from memcanvas_server import create_app


def test_fastapi_sse_stream_persisted_runs_and_otlp_export(tmp_path: Path, monkeypatch) -> None:
    app = create_app(tmp_path / "ws_stream", auth_token=None, auto_seed_demo=True)
    from scripted_dialect import ScriptedDialect

    ScriptedDialect(monkeypatch, app, "Grounded recommendation [d_vortex].")
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/api/canvases/comp_retrieval_proposal/coding/stream",
            json={
                "prompt": "Summarize the retrieval decision",
                "model": "mock-agent-v1",
                "working_budget": 400,
                "permission_mode": "read-only",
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
        assert len(detail["spans"]) >= 1

        otlp = client.get(f"/api/agent/runs/{run_id}/otlp").json()
        assert len(otlp["resourceSpans"][0]["scopeSpans"][0]["spans"]) >= 2

        # Corpus search supports explicit fts mode cleanly.
        search_res = client.post(
            "/api/corpus/search",
            json={"query": "HeliosIndex", "mode": "fts", "limit": 5},
        )
        assert search_res.status_code == 200
        assert search_res.json()["mode"] == "fts"
