"""CLI handlers for ambient recall, safe turn extraction, compile, and hash-anchored tidy."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from memcanvas.engine.ambient import project_memory
from memcanvas.engine.auto_memory import capture_turn_memory
from memcanvas.engine.memory_ops import (
    apply_tidy_ops,
    propose_deterministic_tidy_ops,
    undo_tidy_run,
)
from memcanvas.engine.repo_sync import find_project_workspace
from memcanvas.workspace import MemCanvasWorkspace


def _default_canvas_id(ws: MemCanvasWorkspace, canvas_id: str | None) -> str | None:
    if canvas_id:
        return canvas_id
    canvases = ws.store.list_canvases()
    return canvases[0].id if canvases else None


def _ensure_human_admin(ws: MemCanvasWorkspace, canvas_id: str) -> None:
    if not ws.scope.has_role("human", canvas_id, "write"):
        ws.scope.grant("human", canvas_id, "admin")


def _read_hook_payload() -> dict[str, Any]:
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _extract_claude_transcript_last_turn(transcript_path: str) -> tuple[str, str]:
    """Read only the last human prompt and final assistant text from a JSONL transcript."""
    path = Path(transcript_path).expanduser()
    if not path.is_file():
        return "", ""
    last_user, last_assistant = "", ""
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()[-200:]:
            if not line.strip():
                continue
            item = json.loads(line)
            role = item.get("role") or (item.get("message") or {}).get("role")
            content = item.get("content") or (item.get("message") or {}).get("content")
            if isinstance(content, list):
                text = "\n".join(
                    str(part.get("text", ""))
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                ).strip()
            elif isinstance(content, str):
                text = content.strip()
            else:
                text = ""
            if not text:
                continue
            if role == "user":
                last_user = text
            elif role == "assistant":
                last_assistant = text
    except (OSError, ValueError, TypeError):
        return "", ""
    return last_user, last_assistant


def run_compile(
    path: str,
    *,
    query: str,
    canvas_id: str | None = None,
    budget: int = 2000,
) -> dict[str, Any] | None:
    ws_dir = find_project_workspace(path)
    if ws_dir is None:
        return None
    with MemCanvasWorkspace(ws_dir / "memcanvas.db") as ws:
        for cvs in ws.store.list_canvases():
            _ensure_human_admin(ws, cvs.id)
        if canvas_id:
            compiled = ws.compiler.compile("human", canvas_id, query=query, token_budget=budget)
        else:
            compiled = ws.compiler.route_and_compile("human", query=query, token_budget=budget)
        return {
            "workspace_dir": str(ws_dir),
            "canvas_id": compiled.canvas_id,
            "rendered_context": compiled.text,
            "estimated_tokens": compiled.estimated_tokens,
            "warning_count": len(compiled.warnings),
            "expansion_hints": [h.model_dump(mode="json") for h in compiled.expansion_hints],
        }


def run_ambient(
    path: str,
    *,
    prompt: str = "",
    canvas_id: str | None = None,
    stdin_hook: bool = False,
) -> dict[str, Any] | None:
    payload = _read_hook_payload() if stdin_hook else {}
    effective_path = str(payload.get("cwd") or path)
    effective_prompt = prompt or str(payload.get("prompt") or payload.get("user_prompt") or "")
    ws_dir = find_project_workspace(effective_path)
    if ws_dir is None or not effective_prompt.strip():
        return None
    with MemCanvasWorkspace(ws_dir / "memcanvas.db") as ws:
        cid = _default_canvas_id(ws, canvas_id)
        if not cid:
            return None
        _ensure_human_admin(ws, cid)
        hits, text = project_memory(ws, ws_dir, cid, effective_prompt)
        return {
            "workspace_dir": str(ws_dir),
            "canvas_id": cid,
            "hits": hits,
            "rendered_context": text,
        }


def run_extract(
    path: str,
    *,
    prompt: str = "",
    answer: str = "",
    canvas_id: str | None = None,
    run_id: str = "cli_hook",
    stdin_hook: bool = False,
) -> dict[str, Any] | None:
    payload = _read_hook_payload() if stdin_hook else {}
    effective_path = str(payload.get("cwd") or path)
    eff_prompt = prompt or str(payload.get("prompt") or "")
    eff_answer = answer or str(
        payload.get("final_answer") or payload.get("last_assistant_message") or ""
    )
    if stdin_hook and not eff_prompt and payload.get("transcript_path"):
        eff_prompt, t_ans = _extract_claude_transcript_last_turn(str(payload["transcript_path"]))
        eff_answer = eff_answer or t_ans
    ws_dir = find_project_workspace(effective_path)
    if ws_dir is None or not (eff_prompt.strip() or eff_answer.strip()):
        return None
    with MemCanvasWorkspace(ws_dir / "memcanvas.db") as ws:
        cid = _default_canvas_id(ws, canvas_id)
        if not cid:
            return None
        _ensure_human_admin(ws, cid)
        updates = capture_turn_memory(
            ws,
            ws_dir,
            canvas_id=cid,
            actor_id="human",
            run_id=run_id,
            prompt=eff_prompt,
            final_answer=eff_answer,
        )
        return {
            "workspace_dir": str(ws_dir),
            "canvas_id": cid,
            "captured": updates,
        }


def run_tidy(
    path: str,
    *,
    canvas_id: str | None = None,
    apply_changes: bool = False,
    undo_run_id: str | None = None,
) -> dict[str, Any] | None:
    ws_dir = find_project_workspace(path)
    if ws_dir is None:
        return None
    with MemCanvasWorkspace(ws_dir / "memcanvas.db") as ws:
        cid = _default_canvas_id(ws, canvas_id)
        if not cid:
            return None
        _ensure_human_admin(ws, cid)
        if undo_run_id:
            return undo_tidy_run(ws, cid, undo_run_id)
        if apply_changes:
            return apply_tidy_ops(ws, ws_dir, cid)
        return propose_deterministic_tidy_ops(ws, ws_dir, cid)
