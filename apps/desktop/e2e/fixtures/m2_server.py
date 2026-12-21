"""Isolated M2 engine with scripted read-only workers, failure, retry and handoff."""

import os
from pathlib import Path

from memcanvas_server import main
from memcanvas_server.app import create_app


def fixture(workspace, **kwargs):
    assert Path(workspace).resolve().parent == Path(os.environ["MC_FIXTURE_ROOT"]).resolve()
    kwargs["auto_seed_demo"] = False
    kwargs["event_poll_interval"] = 0.05
    if os.environ.get("MC_V05_COPY") == "1":
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))
        from r4_fixture import copy_v05, hashes

        path = copy_v05(Path(workspace))
        before = hashes(path)
        app = create_app(workspace, **kwargs)
        assert hashes(path) == before
        return app
    if os.environ.get("MC_LEGACY_COPY") == "1":
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))
        from p4_workspace import assert_preserved, legacy_copy

        project = Path(workspace)
        original = legacy_copy(project)
        app = create_app(workspace, **kwargs)
        assert_preserved(project, original)
        return app
    app = create_app(workspace, **kwargs)
    state = app.state.memcanvas
    ws = state.workspace
    if os.environ.get("MC_EMPTY_PROJECT") != "1":
        ws.canvas.create_canvas("human", "空白项目", canvas_id="empty_m2")
    # No gateway should be needed for drafting, dispatch, or memory handoff.
    assert "gateway" not in vars(state)
    return app


if __name__ == "__main__":
    main.create_app = fixture
    main.main()
