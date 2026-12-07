---
name: memcanvas-memory
description: Use MemCanvas as a universal progressive architecture, multimodal artifact, and auditable research memory workspace in Claude Code / Codex.
---

# MemCanvas Progressive Project & Research Workflow (Host Plugin)

Use your host tools to research, edit code, and verify changes. Use MemCanvas MCP tools to persist, lint, version, and trace structured project state and multimodal artifacts.

1. **Orient first**: Call `memcanvas_overview` (without `canvas_id` to see all canvases/capsules, or with `canvas_id` to inspect current topology, mounted attachments, `progress`, and deterministic lint warnings including `STALE_CODE_REF` drift) and `memcanvas_compile` to load budgeted working context.
2. **Respect Expansion Hints & Drift Warnings**:
   - If `memcanvas_compile` surfaces `expansion_hints` on an imported capsule, call `memcanvas_expand` before making a final decision so hidden caveats are never missed.
   - If `memcanvas_overview` reports `STALE_CODE_REF` on a mounted source file, call `memcanvas_sync_drift` to inspect affected modules, decisions, and Git changes.
3. **Construct progressively with universal multimodal graphs (`memcanvas_mutate`)**:
   - Decompose architecture or research pillars into `module` nodes (`progress`: `planned` -> `building` -> `verified` | `blocked`).
   - Mount concrete deliverables as `artifact` nodes with `attachments`:
     - Local source files (`type: "code_ref"`, a repo-relative URI in a bound workspace, and optional `line_start`/`line_end`). MemCanvas fingerprints the selected lines for drift detection.
     - UI screenshots, HTML prototypes, model diagrams, or experiment curves (`type: "image"` or `"html"`).
   - Mount open-source repositories (`type: "repo"`), docs (`type: "url"`), or papers as `reference` nodes.
   - Record key architectural/methodological trade-offs as `decision` nodes, and targeted measurements/constraints/caveats as `evidence` nodes.
   - Connect edges cleanly: `depends_on`, `implements`, `references`, `supports`, `qualifies`, `contradicts`, `supersedes`.
4. **Pack completed subsystems**: Call `memcanvas_pack` when a sub-canvas reaches a milestone so the top-level architecture stays crisp and versioned. Resolve Contract Linter warnings before relying on the capsule downstream.
5. **Invalidate minimally on change**: When a requirement, design, or mounted source file changes, call `memcanvas_trace_impact` to surface the exact downstream modules, artifacts, and dependent canvases to update.

## Coding sync

1. Read persistent engineering rules with `memcanvas_memory` using `action: "read"`, or read the Markdown resource at `memcanvas://workspace/memory`.
2. Call `memcanvas_compile` for the target canvas, then implement and verify the code changes in the repository.
3. Call `memcanvas_sync_drift` with `canvas_id` and `action: "analyze"` to review stale or missing references, downstream impact, and Git changes.
4. Use `memcanvas_mutate` for architecture changes. For reviewed source changes that preserve the architecture, use `memcanvas_sync_drift` with `action: "refresh_fingerprints"` and the affected `node_ids`. Set `mark_verified` when the affected nodes have been verified.
5. Record durable decisions with `memcanvas_memory` using `action: "append"`, a `note`, and an optional `category`. Use `action: "replace"` with `content` when the whole memory document needs updating.
