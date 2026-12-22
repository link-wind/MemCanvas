"""Black-box architecture checks against isolated source trees and tiny ESM builds."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts/ratchets"
MAX = "check_max_lines.py"
FRONT = "check_frontend_boundaries.mjs"
PACKAGES = "check_package_boundaries.py"
RUN = "run_all.py"
LIMITS = "config/ratchets/max-lines.baseline"
BOUNDARIES = "config/ratchets/frontend-boundaries.baseline"
COMPONENT = "apps/desktop/src/Panel.tsx"


def write(root: Path, filename: str, source: str) -> Path:
    file = root / filename
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(source)
    return file


def run(root: Path, script: str, *args: str, fails: bool = False) -> str:
    result = subprocess.run(
        [
            "node" if script.endswith(".mjs") else sys.executable,
            SCRIPTS / script,
            "--root",
            root,
            *args,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    log = result.stdout + result.stderr
    assert (result.returncode != 0) == fails, log
    assert "Traceback" not in log, log
    return log


def test_line_limits_include_untracked_files_and_exclude_comments(tmp_path):
    files = {
        "packages/new.py": 350,
        "apps/desktop/src/model.ts": 350,
        "apps/desktop/src/model.mts": 350,
        "apps/desktop/src/model.cts": 350,
        COMPONENT: 400,
        "tests/test_large.py": 800,
        "apps/desktop/src/model.test.ts": 800,
        "apps/desktop/src/View.test.tsx": 800,
        "apps/desktop/e2e/work.spec.ts": 800,
    }
    for name, count in files.items():
        comment = "# no\n" if name.endswith(".py") else "// no\n/* multi\nline */\n"
        write(tmp_path, name, "\n" + comment + "x = 1\n" * count)
    for ignored in ("node_modules", "dist", "target", "__pycache__", "research"):
        write(tmp_path, f"packages/{ignored}/f.py", "# ratchet-disable\n")
    write(tmp_path, "apps/desktop/src/schema.generated.ts", "x();\n" * 500)
    run(tmp_path, MAX)
    for name in files:
        with (tmp_path / name).open("a") as stream:
            stream.write("x = 2\n")
    errors = run(tmp_path, MAX, "--prune", fails=True)
    for name, count in files.items():
        assert f"{name}: {count + 1} effective lines > {count}" in errors
    assert not (tmp_path / LIMITS).exists()


def test_line_baseline_can_only_shrink(tmp_path):
    name = "packages/legacy.py"
    baseline = write(tmp_path, LIMITS, f"{name} 400\npackages/gone.py 500\n")
    source = write(tmp_path, name, "pass\n" * 401)
    assert name in run(tmp_path, MAX, fails=True)
    run(tmp_path, MAX, "--prune", fails=True)
    assert baseline.read_text() == f"{name} 400\n"
    source.write_text("pass\n" * 362)
    run(tmp_path, MAX, "--prune")
    assert baseline.read_text() == f"{name} 362\n"
    source.write_text("pass\n" * 363)
    run(tmp_path, MAX, fails=True)
    source.write_text("pass\n" * 350)
    write(tmp_path, "packages/split.py", "pass\n" * 13)
    run(tmp_path, MAX, "--prune")
    assert baseline.read_text() == ""
    source.write_text("pass\n" * 351)
    run(tmp_path, MAX, fails=True)


def test_only_bypass_comments_fail(tmp_path):
    write(tmp_path, "tests/test_data.py", 'text = "# ratchet-disable"\n')
    write(tmp_path, COMPONENT, 'const s = "// eslint-disable max-lines";\n')
    run(tmp_path, MAX)
    write(tmp_path, "packages/a.py", "x = 1  # ratchet-disable\n")
    write(tmp_path, COMPONENT, "/* eslint-disable max-lines */\n")
    write(tmp_path, "packages/b.ts", "x(); // oxlint-disable-line other, max-lines\n")
    log = run(tmp_path, MAX, fails=True)
    assert log.count("remove ratchet bypass") == 3


def test_frontend_detects_events_and_whole_maps_only(tmp_path):
    source = write(
        tmp_path,
        COMPONENT,
        """
        const keyed = useAgentThreadsStore(s => s.runsById[id]);
        const value = useAgentThreadsStore.getState().sessionsById;
        // window.addEventListener("mc:ignored", cb);
        window.addEventListener("click", cb);
    """,
    )
    run(tmp_path, FRONT)
    source.write_text("""
        window.dispatchEvent(new CustomEvent<string>(
          "mc:changed", {detail: "x"}));
        window.addEventListener('mc:changed', cb);
        const a = useAgentThreadsStore((s) => (s.runsById));
        const b = useAgentThreadsStore(state => { return state.sessionsById; });
        const { runsById: alias, sessionsById } = useAgentThreadsStore();
    """)
    log = run(tmp_path, FRONT, fails=True)
    assert f"{COMPONENT} dispatchEvent mc:changed: 1 > 0" in log
    assert f"{COMPONENT} addEventListener mc:changed: 1 > 0" in log
    for field in ("runsById", "sessionsById"):
        assert f"{COMPONENT} whole-map {field}: 2 > 0" in log


def test_frontend_prune_never_transfers_or_raises_a_ceiling(tmp_path):
    key = f"{COMPONENT} addEventListener mc:old"
    event = 'window.addEventListener("mc:old", handler);\n'
    baseline = write(tmp_path, BOUNDARIES, f"{key} 2\n")
    source = write(tmp_path, COMPONENT, event + event.replace("mc:old", "mc:new"))
    assert "mc:new" in run(tmp_path, FRONT, "--prune", fails=True)
    assert baseline.read_text() == f"{key} 1\n"
    source.write_text(event * 2)
    assert "2 > 1" in run(tmp_path, FRONT, "--prune", fails=True)
    assert baseline.read_text() == f"{key} 1\n"
    source.unlink()
    run(tmp_path, FRONT, "--prune")
    assert baseline.read_text() == ""
    source.write_text(event)
    run(tmp_path, FRONT, fails=True)


def test_package_rules_cover_lazy_imports_and_dotted_names(tmp_path):
    core = write(
        tmp_path,
        "packages/memcanvas-core/src/main.py",
        """
import os, memcanvas_mcp.server
from memcanvas_server import app
def lazy():
    import numpy as np
    from sklearn.mixture import GaussianMixture
    __import__("scikit-learn")
""",
    )
    server = write(
        tmp_path,
        "packages/memcanvas-server/src/main.py",
        """
import research.foo
from memcanvas_eval.backends import retrieval
import fastembed
importlib.import_module("umap")
""",
    )
    log = run(tmp_path, PACKAGES, fails=True)
    for name in (
        "memcanvas_mcp.server",
        "memcanvas_server",
        "numpy",
        "sklearn.mixture",
        "scikit-learn",
        "research.foo",
        "memcanvas_eval.backends",
        "fastembed",
        "umap",
    ):
        assert f"must not import {name}" in log
    core.write_text('# import numpy\ns = "import fastembed"\n')
    server.write_text("from memcanvas import MemCanvasWorkspace\n")
    run(tmp_path, PACKAGES)


def test_runner_requires_build_and_checks_real_static_edges(tmp_path):
    desktop = tmp_path / "apps/desktop"
    (desktop / "src").mkdir(parents=True)
    assert "4/4" in run(tmp_path, RUN)
    assert "Missing apps/desktop/dist" in run(tmp_path, RUN, "--require-dist", fails=True)
    audit = "e2e/check-chat-bundle.mjs"
    write(desktop, audit, (ROOT / "apps/desktop" / audit).read_text())
    (desktop / "node_modules").symlink_to(
        ROOT / "apps/desktop/node_modules", target_is_directory=True
    )
    write(desktop, "dist/index.html", '<script src="/assets/index-1.js"></script>')
    imports = ""
    for chunk in ("BotHome", "RepoPage", "vendor-flow", "vendor-elk", "TaskPlanWorkbench"):
        write(desktop, f"dist/assets/{chunk}-1.js", "export {};")
        imports += f'import("./{chunk}-1.js");\n'
    write(desktop, "dist/assets/index-1.js", imports)
    assert "5/5" in run(tmp_path, RUN, "--require-dist")
    write(desktop, "dist/assets/BotHome-1.js", 'import "./RepoPage-1.js";')
    assert "Failed: check-chat-bundle.mjs" in run(tmp_path, RUN, fails=True)


def test_ui_design_ratchet_blocks_new_css_and_raw_hex(tmp_path):
    ui_script = "check_ui_design.py"
    write(tmp_path, "apps/desktop/src/styles/app.css", ":root { --ok: #121213; }\n")
    write(tmp_path, "apps/desktop/src/features/demo.tsx", 'export const x = "var(--ok)";\n')
    assert "0 errors" in run(tmp_path, ui_script)
    bad_css = write(tmp_path, "apps/desktop/src/features/rogue.css", ".x { color: red; }\n")
    assert "new stylesheet forbidden" in run(tmp_path, ui_script, fails=True)
    bad_css.unlink()
    bad_tsx = write(tmp_path, "apps/desktop/src/features/hex.tsx", 'export const c = "#11121b";\n')
    assert "raw #hex" in run(tmp_path, ui_script, fails=True)
    bad_tsx.unlink()
    assert "0 errors" in run(tmp_path, ui_script)
