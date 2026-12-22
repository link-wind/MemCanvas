"""Scripted Codex app-server modes for Orca v0.7 E2E tests (zero paid model calls)."""

from __future__ import annotations

import json
import os
import select
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any


def handle_model_list(send: Callable[..., None], request_id: Any) -> None:
    send(
        id=request_id,
        result={
            "data": [
                {
                    "id": "gpt-5.4",
                    "displayName": "GPT-5.4",
                    "isDefault": True,
                    "defaultReasoningEffort": "medium",
                    "supportedReasoningEfforts": [
                        {"reasoningEffort": "medium"},
                        {"reasoningEffort": "high"},
                    ],
                },
                {
                    "id": "gpt-5.3-codex",
                    "displayName": "GPT-5.3 Codex",
                    "isDefault": False,
                    "defaultReasoningEffort": "medium",
                    "supportedReasoningEfforts": [
                        {"reasoningEffort": "low"},
                        {"reasoningEffort": "medium"},
                        {"reasoningEffort": "high"},
                    ],
                },
            ]
        },
    )


def handle_orca_turn(
    *,
    mode: str,
    text: str,
    cwd: str,
    readonly: bool,
    turn: dict[str, Any],
    send: Callable[..., None],
    event: Callable[..., None],
) -> None:
    root = Path(os.environ["MC_FIXTURE_ROOT"]).resolve()
    effort = turn["params"].get("effort") or "default"
    if "ORCA_MEDIA" in text:
        blocks = turn["params"].get("input") or []
        images = [
            b for b in blocks
            if isinstance(b, dict)
            and b.get("type") == "localImage"
            and Path(str(b.get("path") or "")).is_file()
            and Path(str(b.get("path") or "")).read_bytes().startswith(b"\x89PNG")
        ]
        has_pasted = "## Attached Files & Context" in text and "pasted-" in text
        answer = f"MEDIA_OK images={len(images)} has_pasted_text={has_pasted} model={mode} effort={effort}"
        event("item/completed", item={"type": "agentMessage", "id": "media", "text": answer})
        event("turn/completed", turn={"id": "turn", "status": "completed"})
        return
    if "ORCA_LONG" in text:
        body = "\n\n".join(f"历史段落 {i}: 保持阅读位置不被流式输出抢滚。" for i in range(1, 35))
        event("item/completed", item={"type": "agentMessage", "id": "long", "text": body})
        event("turn/completed", turn={"id": "turn", "status": "completed"})
        return
    if "ORCA_MIX" in text:
        if not readonly:
            Path("codex_mix.txt").write_text(f"model={mode} effort={effort}\n", encoding="utf-8")
        answer = f"Codex 混编完成 · model={mode} · effort={effort}"
        event("item/completed", item={"type": "agentMessage", "id": "mix", "text": answer})
        event("turn/completed", turn={"id": "turn", "status": "completed"})
        return
    tool_item = {"type": "commandExecution", "id": "t1", "command": "echo inspect", "cwd": cwd}
    event("item/started", item=tool_item)
    event("item/completed", item={**tool_item, "exitCode": 0, "status": "completed", "aggregatedOutput": "ok"})
    steered: list[str] = []
    if "ORCA_WAIT" in text:
        marker = root / "release-orca"
        deadline = time.monotonic() + 30
        while not marker.exists() and time.monotonic() < deadline:
            ready_in, _, _ = select.select([sys.stdin], [], [], 0.05)
            if ready_in:
                line = sys.stdin.readline()
                if not line:
                    break
                msg = json.loads(line)
                if msg.get("method") == "turn/steer":
                    steered.append(msg["params"]["input"][0]["text"])
                    send(id=msg["id"], result={"turnId": "turn"})
                elif msg.get("method") == "turn/interrupt":
                    send(id=msg["id"], result={})
                    event("turn/completed", turn={"id": "turn", "status": "interrupted"})
                    return
    note = f" · steered={','.join(steered)}" if steered else ""
    answer = f"ORCA_DONE model={mode} effort={effort}{note} prompt={text.splitlines()[-1]}"
    event("item/completed", item={"type": "agentMessage", "id": "reply", "text": answer})
    event("turn/completed", turn={"id": "turn", "status": "completed"})
