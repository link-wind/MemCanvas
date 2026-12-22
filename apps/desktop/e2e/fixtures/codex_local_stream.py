"""Offline Codex local-mode streaming and backpressure probes."""

import os
from pathlib import Path


def stream_local(text, scope, send, receive, event):
    import time

    root = Path(os.environ["MC_FIXTURE_ROOT"])
    probe = next((p for p in ("压力 A", "验证压力 B") if p in text), None)
    question = "验证交互并确认下一步" in text or probe == "验证压力 B"
    if question:
        send(
            id=601,
            method="item/tool/requestUserInput",
            params={
                **scope,
                "itemId": "call",
                "questions": [
                    {
                        "id": "choice",
                        "question": "是否继续检查？",
                        "options": [{"label": "继续"}, {"label": "暂停"}],
                    }
                ],
            },
        )
        assert receive()["id"] == 601
    if probe:

        def wait_for_marker(name):
            deadline = time.monotonic() + 75
            while not (root / name).exists():
                assert time.monotonic() < deadline
                time.sleep(0.04)

        wait_for_marker("start-streams")
        for i in range(1, 10001):
            event("item/agentMessage/delta", itemId="load", delta=f"{probe[-1]}{i:05d}\n")
            if i % 20 == 0:
                time.sleep(0.04)
        wait_for_marker("finish-streams")
    elif not question:
        for i in range(1200):
            event(
                "item/agentMessage/delta",
                itemId="load",
                delta=f"界面检查 · 进程 {os.getpid()} · 采样 {i} {int(time.time() * 1000)}\n",
            )
            time.sleep(0.05)
    event(
        "item/agentMessage/delta",
        itemId="end",
        delta=f"{probe[-1]} 输出结束" if probe else "检查结束",
    )
    event("turn/completed", turn={"id": "turn", "status": "completed"})
