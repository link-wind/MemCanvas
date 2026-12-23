---
name: memcanvas-memory
description: Use MemCanvas auditable contractual memory (MCP + CLI + hooks) for project architecture, caveats, decisions, and code drift across Claude Code, Codex, Cursor, and Antigravity.
---

# MemCanvas v0.4 — Auditable Contractual Memory Skill

MemCanvas gives coding agents a **two-tier auditable memory loop** backed by a portable `.memcanvas/memcanvas.db` SQLite database shared across standalone CLIs and MemHarness:

- **Hot Path (Every Turn, Zero Extra LLM Calls)**:
  - Pre-turn recall (`memcanvas ambient` / `memcanvas_compile`) surfaces relevant project rules and flags stale `code_ref` fingerprints with `[code drift]`.
  - Post-turn capture (`memcanvas extract`) deterministically records explicit decisions/constraints while blocking secrets and prompt injections.
  - Bounded maintenance (`memcanvas tidy`) uses `L<n>#<hash>` anchors with a hard `<= 25%` loss cap and one-click undo.
- **Cold Path (Milestones & Cross-Module Contracts)**:
  - Model architecture into 4 zones (`entry`, `core`, `external`, `crosscutting`) with real `code_ref` paths.
  - Pack milestones into versioned `CapsuleContract` snapshots (`memcanvas_pack`) with static **L1/L2 validation** (diamond version skew, constraint conflicts, unstated `contradicts`/`qualifies`/`supersedes` risk edges).
  - After code changes, run `memcanvas_sync_drift` and `memcanvas_trace_impact` to locate only affected downstream canvases.

## Quick Workflow

1. **Start of task**: call `memcanvas_compile(query="your current task")` (omit `canvas_id` to auto-route across canvases). Check returned `caveats` and `composition_findings`. Follow relevant `expansion_hints` with `memcanvas_expand` before relying on a compressed capsule.
2. **Record decisions & architecture**: call `memcanvas_mutate(canvas_id=..., expected_rev=..., upsert_nodes=[...], link_edges=[...])`. Aim for ~1.2–1.6 edges/node without transitive shortcuts.
3. **Verify code drift**: call `memcanvas_sync_drift(action="analyze", canvas_id=...)` after code edits; refresh fingerprints only after verifying unchanged responsibilities.
4. **Milestone packing (full profile)**: call `memcanvas_pack` with grounded `key_claims`, `caveats_and_assumptions`, typed `assumptions`/`constraints`, and `dependencies`.

## Profiles

- **Slim profile (`--profile slim`, 5 tools — ~60% lower schema overhead)**: `memcanvas_compile`, `memcanvas_overview`, `memcanvas_mutate`, `memcanvas_expand`, `memcanvas_sync_drift`.
- **Full profile (default, 10 tools)**: adds `memcanvas_init_repo`, `memcanvas_pack`, `memcanvas_propose`, `memcanvas_trace_impact`, `memcanvas_memory`.
