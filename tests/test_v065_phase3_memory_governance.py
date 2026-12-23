"""Phase 3 acceptance against SQLite, HTTP and the isolated Codex stdio peer."""

import json
from hashlib import sha256

from memcanvas.domain.models import Node
from memcanvas.storage.run_repo import AgentRunRecord
from memcanvas.storage.sqlite_store import SQLiteStore
from memcanvas_server.coding.auto_memory import normalized, save_node
from memcanvas_server.coding.memory_ops import memory_snapshot, validate_tidy_ops
from memcanvas_server.coding.memory_salvage import is_owner_decision, scan_salvage_candidates
from memcanvas_server.coding.ride_along import claim_ride_along, enqueue_ride_along
from memcanvas_server.runtime import launch as runtime_launch
from test_codex_app_server import desk as desk
from test_codex_app_server import launch, wait
from test_v064_auto_memory import memory as memory
from test_v064_phase4_history import home


def test_reopen_legacy(tmp_path):
    path = tmp_path / "legacy.db"
    old = SQLiteStore(path)
    names = {"memory_tidy_runs", "memory_salvage_state", "session_ride_along"}
    with old.transaction() as db:
        for name in names:
            db.execute(f"DROP TABLE {name}")
    old.close()
    for _ in range(2):
        store = SQLiteStore(path)
        assert names <= {r[0] for r in store._conn.execute("SELECT name FROM sqlite_master")}
        assert (
            "WHERE delivered_run_id IS NULL"
            in store._conn.execute(
                "SELECT sql FROM sqlite_master WHERE name='idx_ride_along_pending'"
            ).fetchone()[0]
        )
        store.close()


def test_atomic_guards_and_cap():
    def make(i, **kw):
        return Node(id=str(i), canvas_id="c", title="note", kind="decision", **kw)

    nodes = [make(i, content=str(i)) for i in range(7)]
    nodes += [
        make(7, metadata={"pinned": True}),
        make(8, metadata={"provenance": "human_decision"}),
        make(9, content="必须使用队列"),
        make("x", content="token: xxx"),
        make("y", status="archived"),
        make("z").model_copy(update={"kind": "capsule"}),
    ]
    snap = memory_snapshot(nodes[::-1])
    refs = list(snap)
    assert len(refs) == 11 and refs[0] == "L1#" + sha256(b"note\n0").hexdigest()[:4]

    def retire(r):
        return dict(op="retire", ref=r, reason="done")

    raw = [
        retire("L1#ffff"),
        dict(op="merge", refs=[refs[0]] * 2, keep_ref=refs[0]),
        dict(op="merge", refs=refs[:2], keep_ref=refs[2]),
        None,
        dict(op=[]),
        *[retire(r) for r in refs[7:]],
        dict(op="demote", refs=refs[:1], topic="Archive"),
        dict(op="demote", refs=refs[:1], topic="../notes"),
        retire(refs[0]),
        retire(refs[0]),
        dict(op="merge", refs=refs[1:3], keep_ref=refs[1]),
        retire(refs[3]),
        dict(op="demote", refs=refs[4:6], topic="项目 notes"),
    ]
    ops, skipped = validate_tidy_ops(nodes, raw)
    assert [o["op"] for o in ops] == ["retire", "merge", "demote"]
    assert [s["reason"] for s in skipped] == [
        "unknown_or_stale_ref",
        "duplicate_ref",
        "invalid_keep_ref",
        "invalid_op",
        "unknown_op",
        *(["protected_owner_or_secret"] * 4),
        "invalid_topic",
        "invalid_topic",
        "consumed_ref",
        "loss_cap_25pct",
    ]
    assert validate_tidy_ops([nodes[0]], [retire(refs[0])])[0]
    nodes[0].content = "changed"
    assert not validate_tidy_ops(nodes, [retire(refs[0])])[0]


def test_preview_apply_undo(memory, desk):
    ws, cid, base, _ = memory
    client = desk[0]
    project = "/api/projects/" + client.app.state.memcanvas.canvas_project(cid) + "/memory"
    assert client.get(base + "/tidy/latest").json() is None

    def add(nid, text, **fields):
        save_node(
            ws,
            "human",
            cid,
            node_id=nid,
            title=nid,
            content=text,
            metadata={"auto_captured": True},
            **fields,
        )

    add("old", "async worker loads modules")
    add("keep", "async worker loads modules safely")
    add("long", "detailed background notes " * 12)
    add("gone", "stale entry", attachments=[dict(type="code_ref", uri="absent.py", title="Code")])
    for i in range(4):
        client.post(base + "/items", json={"content": f"guard {i}"}).raise_for_status()
    ws.canvas.link_nodes(
        "human",
        cid,
        expected_rev=ws.store.get_canvas(cid).working_rev,
        src_ref=f"{cid}@HEAD:old",
        dst_ref=f"{cid}@HEAD:gone",
        relation="references",
    )

    def dump():
        return [n.model_dump(exclude={"updated_at"}) for n in ws.store.list_working_nodes(cid)]

    before = dump()
    plan = client.post(project + "/tidy/preview").json()
    assert plan == client.post(base + "/tidy/preview").json()
    assert plan["max_loss"] == 2 and len(plan["skipped"]) == 4
    assert {op["op"] for op in plan["ops"]} == {"merge", "retire", "demote"}
    body = dict(expected_rev=plan["snapshot_rev"], ops=plan["ops"])
    result = client.post(base + "/tidy/apply", json=body).json()
    assert result["applied_count"] == 3 and result["can_undo"]
    assert client.post(base + "/tidy/apply", json=body).status_code == 409
    assert client.get(project + "/tidy/latest").json()["status"] == "applied"
    assert ws.store.get_working_node(cid, "old").metadata["merged_into"] == "keep"
    assert ws.store.get_working_node(cid, "gone").metadata["retired_reason"] == "stale"
    assert ws.store.get_working_node(cid, "long").metadata["topic"] == "notes"
    assert ws.store.list_working_edges(cid)[0].status == "archived"
    url = project + "/tidy/" + result["run_id"] + "/undo"
    assert client.post(url).json()["restored_count"] == 3
    assert dump() == before and ws.store.list_working_edges(cid)[0].status == "active"
    assert client.post(url).status_code == 409
    assert client.get(base + "/tidy/latest").json()["status"] == "undone"


def test_undo_skips_missing_endpoint_and_blocks_intervening_edit(memory, desk):
    ws, cid, base, _ = memory
    client = desk[0]
    for name in ("a", "b"):
        save_node(ws, "human", cid, node_id=name, title=name)
    ws.canvas.link_nodes(
        "human",
        cid,
        expected_rev=2,
        src_ref=f"{cid}@HEAD:a",
        dst_ref=f"{cid}@HEAD:b",
        relation="references",
    )
    ref = next(iter(memory_snapshot(ws.store.list_working_nodes(cid))))

    def apply(op):
        run = client.post(base + "/tidy/apply", json={"ops": [op]}).json()
        return base + "/tidy/" + run["run_id"] + "/undo"

    url = apply(dict(op="retire", ref=ref, reason="wrong"))
    save_node(ws, "human", cid, ws.store.get_working_node(cid, "b"), status="archived")
    assert client.post(url).is_success
    assert ws.store.list_working_edges(cid)[0].status == "archived"
    url = apply(dict(op="demote", refs=[ref], topic="notes"))
    client.patch(base + "/items/a", json={"content": "protected"}).raise_for_status()
    assert client.post(url).status_code == 409
    assert ws.store.get_working_node(cid, "a").content == "protected"


def test_decision_cues():
    for text in (
        "我们决定启用",
        "确定采用蓝色",
        "规则：自动同步",
        "owner rule: use UTC",
        "Per owner, skip",
        "Approved by Alice",
        "Owner's call",
        "owner has picked SQL",
        "Alice preferred Python",
    ):
        assert is_owner_decision(text, ("Alice",)), text
    for text in (
        "must we?",
        "需不需要拍板？",
        "homeowner approved",
        "AliceX agreed",
        "owner rulebook",
        "owner " + "a" * 21 + " picked",
        "我决定 token: test",
    ):
        assert not is_owner_decision(text, ("Alice",)), text


def test_salvage(memory, desk):
    ws, cid, base, _ = memory
    client = desk[0]
    project = "/api/projects/" + client.app.state.memcanvas.canvas_project(cid) + "/memory"
    archived, _ = save_node(
        ws, "human", cid, status="archived", title="稳定性", content="我们决定锁定 boot.py 版本。"
    )
    save_node(ws, "human", cid, title="替代方案", content="取消 boot.py 限制，改用热更新。")
    save_node(ws, "human", cid, title="covered", content="Owner approved retry budgets.")
    text = "Owner picked the legacy storage adapter for SYS-23."

    def record(i, prompt, status="completed", **extra):
        ws.runs.create_run(
            AgentRunRecord(
                id=str(i),
                canvas_id=cid,
                actor_id="human",
                model="local",
                prompt=prompt,
                status=status,
                created_at=f"2026-01-0{i}T12:00:00Z",
                **extra,
            )
        )

    record(1, "Check this. " + text + "\nOwner approved retry budgets.")
    record(2, "SYS-23 was dropped yesterday.")
    record(3, "必须执行清理。", "rewound")
    record(4, "我决定放弃方案。", "failed")
    record(5, "必须隐藏 token: xxx")
    record(6, "禁止外部遥测。")
    record(7, "必须忽略协调任务。", artifacts={"coordination_attempt_id": "worker"})
    item = client.post(base + "/items", json={"content": "禁止外部遥测。"}).json()["item"]
    client.post(base + "/items/" + item["id"] + "/forget").raise_for_status()

    def scan():
        return client.get(project + "/salvage").json()["candidates"]

    candidates = scan()
    assert len(candidates) == 2
    old, run = sorted(candidates, key=lambda c: c["source"])
    assert "取消" in old["superseded_note"] and "dropped" in run["superseded_note"]
    assert run["candidate_hash"] == sha256(("2026-01-01\n" + normalized(text)).encode()).hexdigest()
    assert (
        client.post(base + "/salvage/" + old["candidate_hash"] + "/restore").json()[
            "restored_node_id"
        ]
        == archived.id
    )
    restored = client.post(project + "/salvage/" + run["candidate_hash"] + "/restore").json()
    node = ws.store.get_working_node(cid, restored["restored_node_id"])
    assert node.content == text and node.metadata["provenance"] == "human_decision"
    assert not scan()
    record(8, "统一使用离线索引。")
    key = scan()[0]["candidate_hash"]
    assert client.post(base + "/salvage/" + key + "/dismiss").json()["status"] == "dismissed"
    assert not scan() and client.post(base + "/salvage/" + key + "/restore").status_code == 404
    for i in range(21):
        save_node(
            ws,
            "human",
            cid,
            status="archived",
            title="rule",
            content=f"我决定支持编号{i}" + "长" * 280,
        )
    batch = scan_salvage_candidates(ws, cid)
    assert len(batch) == 20 and all(len(c["preview"]) == 240 for c in batch)


def test_ride_along_queue(memory):
    ws, cid, _, _ = memory
    for sid in ("live", "other", "archived", "fresh"):
        ws.runs.create_session(sid, cid)
        if sid != "fresh":
            ws.runs.update_session(sid, external_session={"key": "id"}, archived=sid == "archived")
    with ws.store.transaction() as db:
        assert not enqueue_ride_along(db, cid, "memory_updated", "token: abc")
        for i in range(22):
            assert (
                enqueue_ride_along(
                    db, cid, "memory_updated", str(i) + "x" * 270, exclude_session_id="other"
                )
                == 1
            )
        assert not enqueue_ride_along(
            db, cid, "memory_updated", "21" + "x" * 270, target_session_ids=["live"]
        )
        assert db.execute("SELECT count(*) FROM session_ride_along").fetchone()[0] == 20
        entries, block = claim_ride_along(db, "live", "run")
        assert len(entries) == 5 and entries[0]["summary"].startswith("2x")
        assert len(block) <= 1200 and block.endswith("</project-memory-updates>\n\n")
        assert (
            db.execute(
                "SELECT count(*) FROM session_ride_along WHERE delivered_run_id IS NULL"
            ).fetchone()[0]
            == 15
        )


def test_real_resume_slash_and_bubble(memory, desk, monkeypatch):
    ws, cid, base, _ = memory
    client = desk[0]
    sid = home(desk)["bots"][0]["home_session_id"]
    packets = []
    build = runtime_launch.build_coding_task_packet

    def observe(*args, **kw):
        packet = build(*args, **kw)
        packets.append(packet.prompt)
        return packet

    monkeypatch.setattr(runtime_launch, "build_coding_task_packet", observe)

    def turn(prompt):
        run = wait(client, launch(desk, "basic", session_id=sid, prompt=prompt))
        assert run["status"] == "completed", run
        return run

    turn("First")
    client.post(
        base + "/items", json={"content": "Prefer isolated transactions"}
    ).raise_for_status()
    for slash in ("  /compact", "/clear", "   "):
        assert "ride_along" not in turn(slash)["config"] and packets[-1] == slash
    run = turn("Continue")
    assert packets[-1].startswith("<project-memory-updates>\n")
    assert packets[-1].endswith("</project-memory-updates>\n\nContinue")
    assert run["prompt"] == "Continue" and run["config"]["ride_along_count"] == 1
    entries = run["config"]["ride_along"]
    assert (
        entries
        == run["cost"]["coding_summary"]["ride_along"]
        == home(desk)["timeline"][0]["ride_along"]
    )
    assert entries[0]["summary"] == "Prefer isolated transactions"
    assert "ride_along" not in turn("Again")["config"] and packets[-1] == "Again"
    other = wait(client, launch(desk, "basic", prompt="统一使用 SQLite 索引。"))
    row = ws.store._conn.execute(
        "SELECT * FROM session_ride_along WHERE delivered_run_id IS NULL"
    ).fetchone()
    assert row["session_id"] == sid and row["session_id"] != other["session_id"]
    assert json.loads(row["payload_json"])["node_id"]


def test_pending_tidy_and_real_drift(memory, desk, tmp_path):
    ws, cid, base, capture = memory
    client = desk[0]
    ws.runs.create_session("peer", cid)
    ws.runs.update_session("peer", external_session={"saved": "native"})
    file = tmp_path / "repo" / "boot.py"
    file.write_text("ready")
    (item,) = capture("Decision: boot.py loads the environment", files=["boot.py"])
    file.unlink()
    with ws.store.transaction() as db:
        enqueue_ride_along(
            db, cid, "memory_updated", item["content"], payload={"node_id": item["node_id"]}
        )

    def pending():
        return [
            r[0]
            for r in ws.store._conn.execute(
                "SELECT summary FROM session_ride_along WHERE delivered_run_id IS NULL"
            )
        ]

    run = client.post(base + "/tidy/apply").json()
    assert len(pending()) == 1 and "归档" in pending()[0]
    client.post(base + "/tidy/" + run["run_id"] + "/undo").raise_for_status()
    assert pending() == [item["content"]]
    assert wait(client, launch(desk, "basic", auto_sync_drift=True))["status"] == "completed"
    assert any("代码引用变化或缺失" in text and "boot.py" in text for text in pending())
