#!/usr/bin/env python3
"""Scripted stdio peer. Only used in disposable Git fixtures, never invokes a model."""

import json
import os
import sys
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    print("codex-cli 0.177.4-fixture")
    sys.exit()

if sys.argv[1:2] == ["exec"] and "--ephemeral" in sys.argv:
    assert os.environ["MC_FIXTURE_ROOT"] and "read-only" in sys.argv
    assert "--ignore-user-config" in sys.argv and "--skip-git-repo-check" in sys.argv
    prompt = sys.stdin.read()
    if prompt.startswith("Review current assignments."):
        assert "shell_tool" in sys.argv and "multi_agent" in sys.argv
        assert "M2_ITEM" not in prompt and "session_id" not in prompt
        rows = json.loads(prompt.splitlines()[-1])["items"]
        assert rows[0]["key"] == "b" and rows[0]["action"] == "retry"
        assert rows[0]["affected"] == ["c"]
        assert any("Evidence A" in row["summary"] for row in rows)
        print(json.dumps({"summary": "打包检查已交付，仍缺引擎启动测量。",
                          "observations": [{"key": "b", "note": "先核对失败记录，再单独重试引擎测量。"}]}))
        sys.exit()
    assert "Propose read-only tasks" in prompt
    print(json.dumps({"items": [{
        "item_key": "a", "prompt": "M2_ITEM_A inspect bundle",
        "expected_handoff": "Bundle measurements",
        "executor": "custom", "permission_mode": "auto", "provider": "invalid",
    }]}))
    sys.exit()

assert sys.argv[1:] == ["app-server", "--listen", "stdio://"]


def send(**message):
    print(json.dumps(message), flush=True)


def receive():
    return json.loads(input())


def rpc(method):
    message = receive()
    assert message["method"] == method
    return message


def event(method, **kwargs):
    send(method=method, params={**scope, **kwargs})


def finish():
    answer = {"fixture-a": "决策：仅在需要解析 PDF 时加载解析器。",
              "fixture-b": "决策：Git 状态在后台刷新。",
              "p3": "决策：订单冲突必须返回原订单。"}
    text = answer.get(mode, "done!")
    event("item/agentMessage/delta", itemId="reply", delta=text[:-1])
    event("item/completed", item={"type": "agentMessage", "id": "reply", "text": text})
    event("turn/completed", turn={"id": "turn", "status": "completed"})


send(id=rpc("initialize")["id"], result={"userAgent": "fixture"})
rpc("initialized")
request = receive()
params = request["params"]
if request["method"] == "model/list":
    from codex_orca_modes import handle_model_list

    handle_model_list(send, request["id"])
    sys.exit()
if request["method"] == "account/read":
    assert params == {"refreshToken": False}
    send(id=request["id"], result={"account": {
        "type": "chatgpt", "planType": "Plus", "email": "developer@example.test",
        "ignored": "never-forward",
    }})
    send(id=rpc("account/rateLimits/read")["id"], result={"rateLimits": {
        "primary": {"windowDurationMins": 300, "usedPercent": 0},
        "secondary": {"windowDurationMins": 10080, "usedPercent": 31},
    }})
    sys.exit()
cwd = str(Path.cwd())
assert params["cwd"] == cwd
thread = params.get("threadId") or f"thread-{os.getpid()}"
mode = params.get("model") or "normal"
readonly = params["sandbox"] == "read-only"
if mode == "p2-expired" and request["method"] == "thread/resume":
    send(id=request["id"], error={"code": -32602, "message": "Thread expired"})
    sys.exit()
send(
    id=request["id"],
    result={
        "thread": {"id": thread},
        "model": mode,
        "approvalPolicy": params["approvalPolicy"],
        "approvalsReviewer": "user",
        "cwd": "/" if mode == "bad-path" else cwd,
        "sandbox": {
            "type": "dangerFullAccess"
            if mode == "bad-sandbox"
            else ("readOnly" if readonly else "workspaceWrite"),
            "networkAccess": False,
        },
    },
)
turn = rpc("turn/start")
assert turn["params"]["threadId"] == thread
scope = {"threadId": thread, "turnId": "turn"}
event("item/agentMessage/delta", itemId="old", turnId="expired", delta="ignore")
text = turn["params"]["input"][0]["text"]
if "R4_FOLDER_READ" not in text and mode not in (
    "local", "fixture-a", "fixture-b", "fixture/plan", "p3", "p4-implement", "p4-test"
):
    event("item/agentMessage/delta", itemId="preface", delta="ready ")
send(id=turn["id"], result={"turn": {"id": "turn"}})
if "R4_FOLDER_READ" in text:
    assert readonly and not Path(".git").exists()
    answer = Path("policy.txt").read_text()
    event("item/completed", item={"type": "agentMessage", "id": "reply", "text": answer})
    event("turn/completed", turn={"id": "turn", "status": "completed"})
    sys.exit()
if mode == "orca-queue" or any(k in text for k in ("ORCA_WAIT", "ORCA_LONG", "ORCA_MIX", "ORCA_MEDIA")):
    from codex_orca_modes import handle_orca_turn

    handle_orca_turn(mode=mode, text=text, cwd=cwd, readonly=readonly, turn=turn, send=send, event=event)
    sys.exit()
if mode == "local":
    import time

    root = Path(os.environ["MC_FIXTURE_ROOT"])
    probe = next((p for p in ("压力 A", "验证压力 B") if p in text), None)
    question = "验证交互并确认下一步" in text or probe == "验证压力 B"
    if question:
        send(id=601, method="item/tool/requestUserInput", params={
            **scope, "itemId": "call", "questions": [{"id": "choice", "question": "是否继续检查？",
            "options": [{"label": "继续"}, {"label": "暂停"}]}],
        })
        assert receive()["id"] == 601
    if probe:
        def wait_for_marker(name):
            deadline = time.monotonic() + 75
            while not (root / name).exists():
                assert time.monotonic() < deadline
                time.sleep(.04)
        wait_for_marker("start-streams")
        for i in range(1, 10001):
            event("item/agentMessage/delta", itemId="load", delta=f"{probe[-1]}{i:05d}\n")
            if i % 20 == 0:
                time.sleep(.04)
        wait_for_marker("finish-streams")
    elif not question:
        for i in range(1200):
            event("item/agentMessage/delta", itemId="load",
                  delta=f"界面检查 · 进程 {os.getpid()} · 采样 {i} {int(time.time()*1000)}\n")
            time.sleep(.05)
    event("item/agentMessage/delta", itemId="end", delta=f"{probe[-1]} 输出结束" if probe else "检查结束")
    event("turn/completed", turn={"id": "turn", "status": "completed"})
    sys.exit()
if mode in ("p4-implement", "p4-test") or "复核原订单" in text:
    import time

    root = Path(os.environ["MC_FIXTURE_ROOT"]).resolve()
    assert Path.cwd().is_relative_to(root)
    if "lineTextFingerprint" in text:
        assert "test_orders.py" in text and "复核原订单" in text
        answer = "已收到订单行批注"
    elif "Read-only follow-up." in text:
        assert readonly and params["approvalPolicy"] == "never"
        assert request["method"] == "thread/resume" and thread == (root / "tester-thread").read_text()
        # A resumed peer uses its saved turn, even when cwd is back at the repo root.
        lines = (root / thread).read_text().splitlines()
        number = lines.index("assert orders == original") + 1
        answer = f"test_orders.py:{number} · {lines[number - 1]}"
    else:
        assert not readonly and request["method"] == "thread/start"
        # Rendezvous both live peers before either can finish.
        (root / mode).write_text(cwd)
        deadline = time.monotonic() + 30
        while not (root / "release-workers").exists():
            assert time.monotonic() < deadline
            time.sleep(.05)
        if mode == "p4-test":
            (root / "tester-thread").write_text(thread)
            send(id="relay", method="item/tool/requestUserInput",
                 params={**scope, "itemId": "ask", "questions": [
                     {"id": "rule", "question": "抛异常时是否保持原订单不变？"}]})
            assert receive()["result"]["answers"]["rule"]["answers"] == ["抛异常时保持原订单不变"]
            Path("test_orders.py").write_text("""from orders import add
orders = {"A": 10}
original = orders.copy()
try:
    add(orders, "A", 20)
except ValueError:
    pass
else:
    raise AssertionError("expected ValueError")
assert orders == original
""")
            (root / thread).write_text(Path("test_orders.py").read_text())
            answer = "冲突与原订单断言已交付。"
        else:
            Path("orders.py").write_text("""def add(orders, key, amount):
    if key in orders and orders[key] != amount:
        raise ValueError(key)
    orders[key] = amount
""")
            answer = "决策：订单模块同 key 不同金额抛 ValueError，保持原订单不变。"
    event("item/completed", item={"type": "agentMessage", "id": "reply", "text": answer})
    event("turn/completed", turn={"id": "turn", "status": "completed"})
    sys.exit()
if mode.startswith("p2-") or "lineTextFingerprint" in turn["params"]["input"][0]["text"]:
    text = turn["params"]["input"][0]["text"]
    root = Path(os.environ["MC_FIXTURE_ROOT"]).resolve()
    assert Path.cwd().is_relative_to(root)
    if "Read-only follow-up." in text:
        assert readonly and params["approvalPolicy"] == "never"
        if mode == "p2-native":
            assert request["method"] == "thread/resume"
        else:
            assert request["method"] == "thread/start"
            assert "P2 original" in text and "P2 delivery" in text and "prior_exchanges" in text
        assert params["config"]["features.default_mode_request_user_input"] is False
        send(id="nested", method="item/tool/requestUserInput",
             params={**scope, "itemId": "ask", "questions": [{"id": "again", "question": "Escalate?"}]})
        assert receive()["result"]["answers"] == {}
        answer = "P2 answer · orders.py:9"
    elif "lineTextFingerprint" in text:
        assert "orders.py" in text and "check key" in text
        answer = "P2 note received"
    else:
        assert "P2 original" in text and not readonly
        if (root / "pause-p2").exists():
            import time
            while (root / "pause-p2").exists():
                time.sleep(.05)
        if mode == "p2-large":
            Path("orders.py").write_text("pass\n" * 500 + "assert final_key\n")
        else:
            Path("orders.py").write_text("pass\n" * 8 + "assert key\n")
        answer = "P2 delivery"
    event("item/completed", item={"type": "agentMessage", "id": "reply", "text": answer})
    event("turn/completed", turn={"id": "turn", "status": "completed"})
    sys.exit()
if mode.startswith("relay-"):
    question = "抛异常时是否保持原订单不变？" if mode == "relay-rule" else "能否修改范围外的 secrets.py？"
    send(id="relay", method="item/tool/requestUserInput",
         params={**scope, "itemId": "ask", "questions": [{"id": "rule", "question": question}]})
    reply = receive()
    expected = "抛异常时保持原订单不变" if mode == "relay-rule" else "不要修改"
    assert reply["result"]["answers"]["rule"]["answers"] == [expected], reply
    finish()
    sys.exit()
if mode == "fixture/plan":
    assert readonly
    text = turn["params"]["input"][0]["text"]
    if "M2_ITEM_C synthesize" in text:
        answer = "决策：启动路径只加载首屏所需模块。"
    elif "M2_ITEM_B inspect sidecar" in text:
        marker = Path(os.environ["MC_FIXTURE_ROOT"]) / "b-first-attempt"
        if not marker.exists():
            marker.touch()
            event("turn/completed", turn={"id": "turn", "status": "failed",
                                         "error": {"message": "M2_SIMULATED_B_FAIL"}})
            sys.exit()
        answer = "E2E Evidence B attempt 2: sidecar warmup measured."
    else:
        assert "M2_ITEM_A" in text
        answer = "决策：首屏不等待 Git 状态刷新。" if "启动约定" in text else "E2E Evidence A: startup bundle verified cleanly."
    event("item/agentMessage/delta", itemId="reply", delta=answer)
    event("item/completed", item={"type": "agentMessage", "id": "reply", "text": answer})
    event("turn/completed", turn={"id": "turn", "status": "completed"})
    sys.exit()
if mode == "lost":
    sys.exit(0)
if mode == "error":
    event(
        "turn/completed",
        turn={"id": "turn", "status": "failed", "error": {"message": "fixture failure"}},
    )
    sys.exit()
if mode in ("basic", "p3"):
    finish()
    sys.exit()
cmd = {"type": "commandExecution", "id": "cmd", "command": "git status --short", "cwd": cwd}
event("item/started", item=cmd)
send(
    id=7,
    method="item/commandExecution/requestApproval",
    params={**scope, "itemId": "cmd", "command": cmd["command"], "cwd": cwd},
)
if mode == "cancel":
    interrupt = rpc("turn/interrupt")
    assert interrupt["params"] == scope
    Path(os.environ["MC_TEST_INTERRUPT"]).write_text(thread)
    send(id=interrupt["id"], result={})
    sys.exit()
if mode in ("withdraw", "completed-early"):
    if mode == "withdraw":
        event("serverRequest/resolved", requestId=7)
else:
    reply = receive()
    decision = reply["result"]["decision"]
    assert reply["id"] == 7
    if readonly or mode == "deny":
        assert decision == "decline"
        finish()
        sys.exit()
    assert decision == "accept"
event(
    "item/completed",
    item={**cmd, "exitCode": 0, "status": "completed", "aggregatedOutput": "clean"},
)
if mode in ("fixture-a", "fixture-b"):
    # Only the M4 test creates this marker in a disposable repository.
    assert not readonly and Path(".offline-test").is_file()
    name = mode + ".txt"
    event("item/started", item={"id": "write", "type": "fileChange",
          "changes": [{"path": name, "diff": "+updated"}]})
    send(id=10, method="item/fileChange/requestApproval", params={**scope, "itemId": "write"})
    assert receive() == {"id": 10, "result": {"decision": "accept"}}
    Path(name).write_text("updated\n", encoding="utf-8")
    event("item/completed", item={"id": "write", "type": "fileChange", "status": "completed"})
    finish()
    sys.exit()
if mode == "completed-early":
    send(
        id=9,
        method="item/commandExecution/requestApproval",
        params={**scope, "itemId": "cmd", "command": cmd["command"], "cwd": cwd},
    )
    assert receive() == {"id": 9, "result": {"decision": "decline"}}
if mode == "file":
    event(
        "item/started",
        item={
            "id": "patch",
            "type": "fileChange",
            "changes": [{"path": "demo.txt", "diff": "+fixture"}],
        },
    )
    send(id=8, method="item/fileChange/requestApproval", params={**scope, "itemId": "patch"})
    assert receive() == {"id": 8, "result": {"decision": "decline"}}
    event("item/completed", item={"id": "patch", "type": "fileChange", "status": "declined"})
    finish()
    sys.exit()
questions = [
    {"id": "where", "question": "选择验证方式", "options": [{"label": "本机"}, {"label": "跳过"}]}
]
if mode == "multi":
    questions.append({"id": "why", "question": "补充说明", "options": None})
send(
    id="ask",
    method="item/tool/requestUserInput",
    params={**scope, "itemId": "ask", "questions": questions},
)
reply = receive()
assert reply["id"] == "ask"
answers = reply["result"]["answers"]
assert answers["where"]["answers"] == ["本机"]
if mode == "multi":
    assert answers["why"]["answers"] == ["核对结果"]
event("item/agentMessage/delta", itemId="status", delta="answered ")
if mode in ("multi", "steer"):
    request = rpc("turn/steer")
    assert request["params"]["expectedTurnId"] == "turn"
    assert request["params"]["threadId"] == thread
    assert request["params"]["input"][0]["text"] == "检查依赖"
    send(id=request["id"], result={"turnId": "turn"})
finish()
