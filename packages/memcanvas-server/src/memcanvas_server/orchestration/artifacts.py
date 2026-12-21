"""Capture coordination evidence without mutating the memory graph."""

from typing import Any


def takeaways(seed: dict[str, Any] | None, result: dict[str, Any]) -> dict[str, Any] | None:
    if not seed:
        return None
    code = result.get("coding_summary", {})
    summary = result.get("final_answer") or code.get("diff_stat") or ""
    return {
        **seed,
        "summary": summary,
        **{
            k: result.get(k) or code.get(k) or []
            for k in ("changed_files", "commands", "omissions", "open_risks", "evidence_refs")
        },
    }
