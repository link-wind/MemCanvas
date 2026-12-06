---
name: memcanvas-memory
description: Use MemCanvas as a universal progressive architecture, multimodal artifact, and auditable research memory workspace in Claude Code / Codex.
---

# MemCanvas Progressive Project & Research Workflow (Host Plugin)

You already have your own native search, file reading, code editing, and shell tools — **keep using them** to research, write code, and generate UI mockups or experiment plots. Use the 6 `memcanvas_*` MCP tools strictly to persist, lint, version, and trace **structured project state and multimodal artifacts**:

1. **Orient first**: Call `memcanvas_overview` (without `canvas_id` to see all canvases/capsules, or with `canvas_id` to inspect current topology, mounted attachments, `progress`, and deterministic lint warnings including `STALE_CODE_REF` drift) and `memcanvas_compile` to load budgeted working context.
2. **Respect Expansion Hints & Drift Warnings**:
   - If `memcanvas_compile` surfaces `expansion_hints` on an imported capsule, call `memcanvas_expand` before making a final decision so hidden caveats are never missed.
   - If `memcanvas_overview` reports `STALE_CODE_REF` on a mounted source file, call `memcanvas_trace_impact` on that node to inspect affected downstream UI mockups, plots, modules, or decisions.
3. **Construct progressively with universal multimodal graphs (`memcanvas_mutate`)**:
   - Decompose architecture or research pillars into `module` nodes (`progress`: `planned` -> `building` -> `verified` | `blocked`).
   - Mount concrete deliverables as `artifact` nodes with `attachments`:
     - Local source files (`type: "code_ref"`, `uri: "/abs/path/to/file.ts"`, optional `line_start`/`line_end` — MemCanvas automatically fingerprints `sha256` for drift detection).
     - UI screenshots, HTML prototypes, model diagrams, or experiment curves (`type: "image"` or `"html"`).
   - Mount open-source repositories (`type: "repo"`), docs (`type: "url"`), or papers as `reference` nodes.
   - Record key architectural/methodological trade-offs as `decision` nodes, and targeted measurements/constraints/caveats as `evidence` nodes.
   - Connect edges cleanly: `depends_on`, `implements`, `references`, `supports`, `qualifies`, `contradicts`, `supersedes`.
4. **Pack completed subsystems**: Call `memcanvas_pack` when a sub-canvas reaches a milestone so the top-level architecture stays crisp and versioned. Resolve Contract Linter warnings before relying on the capsule downstream.
5. **Invalidate minimally on change**: When a requirement, design, or mounted source file changes, call `memcanvas_trace_impact` to surface the exact downstream modules, artifacts, and dependent canvases to update.
