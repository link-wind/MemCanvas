"""Deterministic Codex app-server transcript in a disposable test checkout."""

import os
import time
from pathlib import Path


def rich_turn(event, readonly):
    for delta in ["先核对问候函数的默认行为，", "再检查空白输入与自定义姓名。"]:
        event("item/reasoning/summaryTextDelta", itemId="thought", delta=delta)
        time.sleep(0.5)
    path = Path("app.py")
    original = path.read_text() if path.exists() else "def greet(): return 'hello'"
    updated = 'def greet(name=""):\n    return f"Hello, {name.strip() or \'World\'}!"\n'
    for tool, args, output in [
        ("Read", {"file_path": "app.py"}, original),
        ("Edit", {"file_path": "app.py"}, updated),
        ("Bash", {"command": "pytest -q"}, "3 passed in 0.04s"),
    ]:
        item = dict(type="mcpToolCall", id=tool, tool=tool, server="local", arguments=args)
        event("item/started", item=item)
        if tool == "Edit" and not readonly:
            path.write_text(updated)
        time.sleep(0.08)
        event("item/completed", item=dict(item, status="completed", result=output))
    answer = (
        "### 问候函数已更新\n\n"
        "在 `app.py` 中加入了可选的姓名参数。传入空白字符串时会使用 **World**，"
        "已有的无参数调用仍然有效。\n\n"
        "以下是批量输入的回归样例，覆盖默认值、前后空格与多语言姓名。\n\n"
        "```python\n"
        + "assert greet() == 'Hello, World!'\n"
        + "assert greet('  林  ') == 'Hello, 林!'\n"
        + "names = "
        + repr([f"example-{i:03}" for i in range(120)])
        + "\nassert all(name in greet(name) for name in names)"
        + "\n```\n\n三个测试均通过，调用方无需修改。"
    )
    for i in range(0, len(answer), 120):
        event("item/agentMessage/delta", itemId="reply", delta=answer[i : i + 120])
        time.sleep(0.02)
    event("item/completed", item={"type": "agentMessage", "id": "reply", "text": answer})
    event("turn/completed", turn={"id": "turn", "status": "completed"})


def handle_turn(text, turn, send, event, readonly, request):
    task = text.split("## User Task\n\n")[-1].split("\n\n")[0]
    if task == "给出问候函数的 TypeScript 实现，并检查空白输入。":
        root = Path(os.environ["MC_FIXTURE_ROOT"])

        def wait_for(marker):
            deadline = time.monotonic() + 40
            while not (root / marker).exists():
                assert time.monotonic() < deadline
                time.sleep(0.04)

        send(id=turn["id"], result={"turn": {"id": "turn"}})
        wait_for("start-answer")
        event("item/reasoning/summaryTextDelta", itemId="thought", delta="核对空白输入的默认值。")
        item = dict(type="mcpToolCall", id="read", tool="Read", server="local",
                    arguments={"file_path": "app.py"})
        event("item/started", item=item)
        event("item/completed", item=dict(item, status="completed", result="def greet(): ..."))
        answer = (
            "用 `trim()` 清除首尾空格，空白姓名回退到默认值。\n\n"
            "```ts\nexport function greet(name: string) {\n"
            "  const displayName = name.trim() || 'World';\n"
            "  return `Hello, ${displayName}!`;\n}\n```"
        )
        event("item/agentMessage/delta", itemId="reply", delta=answer)
        wait_for("finish-answer")
        answer += "\n\n传入空格时，返回 `Hello, World!`。"
        event("item/completed", item={"type": "agentMessage", "id": "reply", "text": answer})
        event("turn/completed", turn={"id": "turn", "status": "completed"})
        return True
    if task.startswith("为问候函数添加姓名参数"):
        send(id=turn["id"], result={"turn": {"id": "turn"}})
        rich_turn(event, readonly)
        return True
    if task == "v065-offer":
        send(id=turn["id"], result={"turn": {"id": "turn"}})
        answer = (
            '建议安排独立审查，核对本次变更和回归风险。\n\n```memcanvas-bot-offer\n'
            '{"name":"边界审查官","template_key":"reviewer","default_agent":"codex",'
            '"default_model":"basic","default_skills":["review"]}\n```'
        )
        event("item/completed", item={"type": "agentMessage", "id": "reply", "text": answer})
        event("turn/completed", turn={"id": "turn", "status": "completed"})
        return True
    if task == "history-probe":
        send(id=turn["id"], result={"turn": {"id": "turn"}})
        event("item/agentMessage/delta", itemId="reply", delta=request["method"] + text)
        event("turn/completed", turn={"id": "turn", "status": "completed"})
        return True
    return False
