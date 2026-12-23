---
name: memcanvas-memory
description: Use MemCanvas MCP for project architecture, evidence, compositional memory and code drift in Claude Code or Codex.
---

# MemCanvas v0.3

Start with `memcanvas_compile(query="the current task")`. Omit `canvas_id` to auto-route across canvases in one call. Check the returned caveats and composition findings. Follow relevant `expansion_hints` with `memcanvas_expand` before relying on a capsule. Use `include_report=true` for the selection audit.

## Workspace and profiles

Set the MemCanvas checkout path in `mcp.json` and launch from the target project. The template uses `uv run --project` to keep the caller's working directory. Without `--workspace`, the server prefers a local `.memcanvas/`, then a bound workspace, then `~/.memcanvas/<repo-slug>` for a Git repo. Outside a project it falls back to `~/.memcanvas/default_workspace`.

The default full profile exposes eleven tools. For `--profile slim`, append `"--profile", "slim"` to the server's `args` after `memcanvas-mcp`. Slim exposes six tools including compile, overview, mutate, expand, sync_drift and thread_read. For omitted history, call `memcanvas_thread_read(session_id, item_id, text_offset=0, max_chars=24000)` and continue at each UTF-16 `next_text_offset` until null. Use the full profile for initialization, packing, impact tracing, workspace rules and proposals.

## Build a four-zone blueprint

Use `memcanvas_init_repo` to seed a new workspace. Inspect the scan against the real source files. Call `memcanvas_overview()` to find canvases and capsules, or pass `canvas_id` for node IDs, edges, lint and `working_rev`. Pass that revision as `expected_rev` when editing.

Use `memcanvas_mutate` to create or update a batch of nodes and links atomically. Give architectural modules a `zone` based on their responsibility. Use `entry` for UI, CLI and API boundaries, `core` for domain logic, `external` for storage and integrations, and `crosscutting` for shared infrastructure, tests and tooling. Mark a supported extension with `extension_point` set to true or a short label.

- Aim for ~1.2–1.6 edges per node on the top-level graph. Omit transitive `depends_on` shortcuts like `A->C` when `A->B->C` exists.
- Link `decision` and `crosscutting` cards only to their primary carrier modules.

Example mutation arguments for a bound repository

```json
{
  "canvas_id": "billing",
  "expected_rev": 3,
  "upsert_nodes": [
    {
      "temp_id": "$api", "kind": "module", "title": "Checkout API",
      "zone": "entry", "extension_point": "Payment providers", "progress": "building",
      "attachments": [
        {"type": "code_ref", "title": "Routes", "uri": "src/api.py", "line_start": 1, "line_end": 24},
        {"type": "html", "title": "Demo", "uri": "artifacts/demo.html"},
        {"type": "image", "title": "Checkout", "uri": "artifacts/checkout.png"}
      ]
    },
    {"temp_id": "$db", "kind": "module", "title": "Ledger", "zone": "external"}
  ],
  "link_edges": [{"src": "$api", "dst": "$db", "relation": "depends_on"}]
}
```

Use real paths. A `code_ref` fingerprints the referenced source range. To update a node, send its `node_id` and only changed fields. Link `decision` nodes to supporting or qualifying `evidence`. Keep deliverables on `artifact` nodes and external sources on `reference` nodes.

## Compose versioned capsules

At a milestone, call `memcanvas_pack` with `canvas_id`, `purpose`, `expected_rev` and the relevant `exported_node_ids`. Supply typed v0.3 `CapsuleContract` fields directly as tool arguments.

- Ground `key_claims` in `statement` and `evidence_node_ids`. Record caveats in `caveats_and_assumptions` with `condition` and `source_node_ids`.
- Give `assumptions` a `statement`, `scope` and `source_node_ids`. Add `key`, `expected_value` and `required` for machine-checkable preconditions.
- Give `constraints` a matching `scope`, `key`, string `value`, `severity` (`hard` or `soft`) and `source_node_ids`. Include a human-readable `statement` when useful. MCP maps `scope` to the contract's `domain`.
- List `open_questions` as strings. Mounted dependencies are inferred. For explicit `dependencies`, give each upstream `capsule_id`, its numeric `version` and a `reason`.

Check pack warnings. Mount the result with `memcanvas_mutate` using `import_capsule_id`, `import_zone` and optionally `import_extension_point`. Review `imported_capsule.composition_findings` and canvas lint. L1 flags incompatible dependency versions across paths. L2 checks conflicting constraints and unmet required assumptions. Resolve findings before relying on the composition.

## Review and maintain memory

- Stage tentative knowledge with `memcanvas_propose(action="propose", canvas_id=..., items=[...])`. Include `kind`, `title` and supporting `content`. Review deduplication and supersession matches with `list`, then use `accept` or `reject` with the `proposal_id` and current revision. Run `action="maintenance"` to inspect outstanding issues.
- Read durable rules using `memcanvas_memory(action="read")` or `memcanvas://workspace/memory`. Append confirmed conventions with `action="append"` and a `note`.
- After code changes, run `memcanvas_sync_drift(action="analyze", canvas_id=...)` and inspect downstream changes with `memcanvas_trace_impact`. Update changed architecture via `memcanvas_mutate`. Refresh reviewed, unchanged responsibilities with `action="refresh_fingerprints"` and the affected `node_ids`. Set `mark_verified` only after verification.
