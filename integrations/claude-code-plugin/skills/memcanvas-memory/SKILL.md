---
name: memcanvas-memory
description: Use MemCanvas auditable contractual memory (MCP + CLI + hooks) for project architecture, caveats, decisions, and code drift in Claude Code.
---

# MemCanvas Memory Plugin for Claude Code

This plugin automatically attaches:
- `memcanvas-mcp` (`--profile slim`, 5 compact tools) scoped to the active repository's `.memcanvas/memcanvas.db`.
- Zero-LLM deterministic lifecycle hooks (`UserPromptSubmit` → `memcanvas ambient`, `Stop` → `memcanvas extract`).

## Recommended Usage

1. Initialize once per repository with `memcanvas init` (or `memcanvas_init_repo` when using the full profile).
2. Before complex edits, call `memcanvas_compile(query="<task>")` and inspect caveats and `expansion_hints`.
3. Call `memcanvas_expand` whenever a compressed capsule caveat touches your target module.
4. Persist durable architectural modules and `code_ref` links via `memcanvas_mutate`, and run `memcanvas_sync_drift` after code edits.
