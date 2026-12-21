"""Build a disposable pre-P2/P3 DB and a real worktree, shared by HTTP and browser tests."""

import shutil
import sqlite3
import subprocess
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from memcanvas.engine.repo_sync import bind_workspace_repo
from memcanvas.workspace import MemCanvasWorkspace

CHECKOUT = "wt_" + "a" * 32
BRANCH = "memcanvas/" + CHECKOUT
HISTORY = (
    "orchestration_plans",
    "plan_node_runs",
    "agent_runs",
    "agent_sessions",
    "execution_checkouts",
    "working_nodes",
    "snapshots",
    "snapshot_nodes",
)


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True, timeout=15).strip()


def legacy_copy(project: Path) -> Path:
    root = project.parent
    repo = root / "legacy-repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(
        repo,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.test",
        "commit",
        "--allow-empty",
        "-qm",
        "v04",
    )
    project.mkdir(exist_ok=True)
    bind_workspace_repo(project, repo)
    tree = project / "checkouts" / CHECKOUT
    git(repo, "worktree", "add", "-q", "-b", BRANCH, str(tree))
    src = root / "v04.db"
    now = datetime.now(UTC).isoformat()
    with MemCanvasWorkspace(src, local_owner_id="human") as ws:
        cid = ws.canvas.create_canvas("human", "历史项目", canvas_id="cvs_legacy").id
        node, rev = ws.canvas.upsert_node(
            "human",
            cid,
            expected_rev=0,
            kind="decision",
            title="历史订单约定",
            content="订单保留原始金额",
        )
        ws.canvas.commit_snapshot("human", cid, expected_rev=rev, commit_msg="旧版已采纳")
        ws.runs.create_session(
            "old_chat",
            cid,
            title="历史订单会话",
            executor="codex",
            external_session={"codex": "old-thread"},
        )
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("ALTER TABLE agent_runs DROP COLUMN memory_hits_json")
        db.execute("ALTER TABLE agent_runs DROP COLUMN follow_up_of_attempt_id")
        db.execute(
            """INSERT INTO agent_runs (id,canvas_id,session_id,actor_id,prompt,model,status,
               final_answer,created_at,finished_at,checkout_id)
               VALUES ('old_run',?,'old_chat','human','旧版问题','basic',
                       'completed','旧版交付摘要',?,?,?)""",
            (cid, now, now, CHECKOUT),
        )
        db.execute(
            """INSERT INTO orchestration_plans (id,canvas_id,title,status,max_concurrency,
               frozen_rev,checked_rev,created_at,updated_at,plan_kind)
               VALUES ('old_plan',?,'历史验收计划','completed',2,?,?,?,?,'legacy')""",
            (cid, rev, rev, now, now),
        )
        db.execute(
            """INSERT INTO plan_node_runs (id,plan_id,node_id,position,depends_on_node_ids_json,
               frozen_json,executor,model,execution_location,permission_mode,status,session_id,
               run_id,checkout_id,verification_status)
               VALUES ('old_item','old_plan',?,0,'[]','{}','codex','basic','worktree','ask',
                       'verified','old_chat','old_run',?,'verified')""",
            (node.id, CHECKOUT),
        )
        db.execute(
            """INSERT INTO execution_checkouts (id,canvas_id,session_id,run_id,initial_run_id,
               repo_root,worktree_path,branch_name,base_sha,target_branch,status,created_at,updated_at)
               VALUES (?,?,'old_chat','old_run','old_run',?,?,?,?,'main','ready',?,?)""",
            (CHECKOUT, cid, str(repo), str(tree), BRANCH, git(repo, "rev-parse", "HEAD"), now, now),
        )
    shutil.copyfile(src, project / "memcanvas.db")
    return src


def assert_preserved(project: Path, source: Path) -> None:
    with closing(sqlite3.connect(project / "memcanvas.db")) as db:
        db.execute("ATTACH DATABASE ? AS old", (str(source),))
        for table in HISTORY:
            columns = [c[1] for c in db.execute(f"PRAGMA old.table_info({table})")]
            names = ",".join(columns)
            assert db.execute(f"SELECT count(*) FROM old.{table}").fetchone()[0] > 0
            assert not db.execute(
                f"SELECT {names} FROM old.{table} EXCEPT SELECT {names} FROM main.{table}"
            ).fetchall(), table
        assert db.execute(
            "SELECT follow_up_of_attempt_id,memory_hits_json FROM main.agent_runs"
        ).fetchall() == [(None, "[]")]
        assert not db.execute("PRAGMA main.foreign_key_check").fetchall()
    tree = project / "checkouts" / CHECKOUT
    assert git(tree, "branch", "--show-current") == BRANCH
    assert git(tree, "rev-parse", "HEAD") == git(
        project.parent / "legacy-repo", "rev-parse", "main"
    )
