
import os
from pathlib import Path

from memcanvas_server import main
from memcanvas_server.app import create_app


def fixture(workspace, **kwargs):
    assert Path(workspace).resolve().parent == Path(os.environ["MC_FIXTURE_ROOT"]).resolve()
    kwargs["auto_seed_demo"] = False
    app = create_app(workspace, **kwargs)
    state = app.state.memcanvas
    ws = state.workspace
    ws.canvas.create_canvas("human", "工作台", canvas_id="desk")
    for key, title in (("alpha", "检查界面"), ("beta", "验证交互")):
        ws.runs.create_session(key, "desk", title=title, model="local")
    os.environ.setdefault("MEMCANVAS_CODEX_BIN", str(Path(__file__).with_name("codex_cli.py")))
    return app


if __name__ == "__main__":
    main.create_app = fixture
    main.main()
