---
name: memcanvas-memory
description: Use MemCanvas as an auditable contractual memory workspace during long-horizon research, architecture design, or multi-step debugging in Claude Code / Codex.
---

# MemCanvas Memory Workflow (Host Plugin)

You already have your own native search, file reading, and shell tools — **keep using them** to gather facts. Use the 6 `memcanvas_*` MCP tools strictly to persist, lint, reuse, and invalidate **structured cognitive state**:

1. **Orient first**: Call `memcanvas_overview` (without `canvas_id` to see canvases/capsules, or with `canvas_id` to inspect current topology and epistemic lint warnings) and `memcanvas_compile` to load budgeted working context.
2. **Respect Expansion Hints**: If `memcanvas_compile` surfaces `expansion_hints` on an imported capsule, call `memcanvas_expand` before making a final decision so hidden caveats are never missed.
3. **Write epistemic graphs, not flat notes**: After gathering evidence with your native tools, persist structured findings atomically with `memcanvas_mutate`:
   - Put concrete facts/measurements in `evidence` nodes (with `source_ref` pointing to file paths, commit hashes, URLs, or papers).
   - Separate `claim`, `decision`, and `question` nodes.
   - Always connect `supports`, and actively add `contradicts` / `qualifies` / `supersedes` edges for trade-offs, limitations, and refutations.
4. **Pack completed sub-investigations**: Call `memcanvas_pack` when a canvas reaches a milestone. Fix any Contract Linter warnings before relying on the capsule downstream.
5. **Invalidate minimally**: When new evidence refutes an earlier finding, call `memcanvas_trace_impact` to see the exact downstream nodes and canvases that need re-evaluation.
