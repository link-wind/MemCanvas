"""Per-turn stats and lazy, bounded Git review against disposable repositories."""

import pytest
from fastapi.testclient import TestClient
from memcanvas_server.coding.checkout import collect_execution_diff, prepare_execution_env
from test_m2_coordination import _git, _make_client
from test_phase2_coding_orchestrator import _stream, _use_python


@pytest.fixture
def direct(tmp_path, monkeypatch):
    app, _, root, base = _make_client(tmp_path, with_repo=True)
    with TestClient(app) as client:
        assert client.post("/api/workspace/bind-repo", json={"repo_root": str(root)}).is_success
        cid = client.post("/api/canvases", json={"title": "P2 direct"}).json()["id"]

        def execute(script):
            _use_python(
                monkeypatch, tmp_path, "from pathlib import Path\n" + script + "\nprint('done')"
            )
            events = _stream(client, cid, coding_agent="custom", auto_sync_drift=False)
            assert events[-1]["event_type"] == "run.completed", events[-1]
            record = app.state.memcanvas.workspace.runs.get_run(events[0]["run_id"])
            summary = record.cost["coding_summary"]
            assert "diff" not in summary

            def preview(path, **extra):
                return client.get(
                    "/api/repo/git/diff", params=dict(run_id=record.id, path=path, **extra)
                )

            return {s["path"]: s for s in summary["changed_file_stats"]}, preview

        yield root, base, execute


def test_changed_only_and_drift_guard(direct):
    root, base, execute = direct
    (root / "unrelated.txt").write_text("leave alone")
    stats, preview = execute(r"""
Path("app.py").write_text("new\nsecond")
Path("README.md").unlink()
Path("new [1].py").write_text("new\nno newline")
Path("binary").write_bytes(b"data\0more")
""")
    assert {path: (s["additions"], s["deletions"]) for path, s in stats.items()} == {
        "app.py": (2, 1),
        "README.md": (0, 1),
        "new [1].py": (2, 0),
        "binary": (0, 0),
    }
    assert all(
        s["base_sha"] == s["head_sha"] == base and s["checkout_id"] is None for s in stats.values()
    )
    assert preview("unrelated.txt").status_code == 404
    assert preview("app.py", checkout_id="other").status_code == 404
    assert "-# Demo" in preview("README.md").json()["diff"]
    assert "+no newline" in preview("new [1].py").json()["diff"]
    assert "+second" in preview("app.py").json()["diff"]
    (root / "app.py").write_text("drift")
    assert preview("app.py").status_code == 409


def test_dirty_baseline_is_per_turn_and_never_persisted(direct):
    root, _, execute = direct
    (root / "app.py").write_text("previous edit\nold value\n")
    (root / "pending.txt").write_text("untracked\n")
    stats, preview = execute(r"""
Path("app.py").write_text("previous edit\nnew value\n")
Path("pending.txt").write_text("untracked\nextra\n")
""")
    assert (stats["app.py"]["additions"], stats["app.py"]["deletions"]) == (1, 1)
    assert stats["pending.txt"]["additions"] == 1
    assert "old value" not in str(stats)
    patch = preview("app.py").json()["diff"]
    assert "-old value" in patch and "+new value" in patch
    assert "+previous edit" not in patch
    assert "+untracked" not in preview("pending.txt").json()["diff"]


def test_large_preview_limits_lines_and_bytes(direct):
    _, _, execute = direct
    stats, preview = execute(r"""
Path("many").write_text("entry\n"*600)
Path("wide").write_text("first\n"+"x"*70000+"\n")
""")
    assert stats["many"]["additions"] == 600
    many = preview("many").json()
    assert many["truncated"] and many["total_lines"] > 600
    assert len(many["diff"].splitlines()) == 400
    wide = preview("wide").json()
    assert wide["truncated"] and "+first" in wide["diff"]
    assert "xxx" not in wide["diff"]


def test_committed_stat_follows_frozen_head(direct):
    root, base, execute = direct
    stats, preview = execute(r"""
import subprocess
Path("app.py").write_text("committed\n")
subprocess.run(["git","commit","-am","delivery"],check=True)
""")
    head = _git(root, "rev-parse", "HEAD")
    assert stats["app.py"]["base_sha"] == base and stats["app.py"]["head_sha"] == head != base
    (root / "app.py").write_text("later\n")
    _git(root, "commit", "-am", "new change")
    patch = preview("app.py").json()["diff"]
    assert "+committed" in patch and "later" not in patch
    assert collect_execution_diff(prepare_execution_env(root, "quiet"))["changed_file_stats"] == []
