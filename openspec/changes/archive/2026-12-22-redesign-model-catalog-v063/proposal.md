## Why

MemCanvas's model catalog service currently fails to load users' real CLI models automatically: Codex probing strips real `HOME`/`CODEX_HOME`, initial catalog reads return stale hardcoded fallback lists (`GPT-5.4`) without waiting or pushing updates over WebSocket, Claude and Antigravity lack zero-chat live discovery, and three frontend views keep disconnected copies of catalog state. Meanwhile, the model picker displays noisy curated/default badges, duplicated Claude aliases, unfolded legacy models, and low-level protocol controls, while the reasoning-effort selector lacks visual hierarchy and silently freezes default models or drops effort arguments on fallback transports.

## What Changes

- **BREAKING** Replace hardcoded fallback model lists (`source: "fallback"`) with a truthful catalog contract (`status: "ready" | "loading" | "signed_out" | "unavailable" | "error"`, `source: "live" | "cached" | "unavailable"`, `stale`, `revision`, `catalog_epoch`, `configured_model`, `configured_effort`, and structured `effort_options`). Empty catalogs never block sending via CLI default or custom model ID.
- Rebuild `memcanvas_server.coding.catalog` as a modular package with layered **account-level trusted base catalogs** (persisted in user-private SQLite `~/.memcanvas/model-catalog-v2.sqlite3` with `inputStamp` fingerprinting and Keychain safety guards) and **project-scoped in-memory runtime observations** so cross-project and cross-account data never mix.
- Add secure zero-chat probes using a sanitized allowlist environment and empty temporary `cwd`: Codex (`app-server` with `-c project_root_markers=[]`, `approval_policy=on-request`, `features.plugins=false`, unified account & `models_cache.json` freshness classification), Claude (`stream-json` 3-request `list_models`/`get_settings`/`initialize` under `--strict-mcp-config --no-session-persistence --setting-sources user`), and Antigravity (`agy models` keeping real variant IDs). Gemini explicitly remains runtime-observation-only (`error: "session_required"`) without creating probe sessions. Workspace `cli_override` binaries are never auto-executed by prewarm, GET, or general refresh.
- Fix real CLI execution fidelity: support multi-transport `effort_transports` so Codex `exec` (including `resume`, non-git folders, and `-i` attachments) passes `-c model_reasoning_effort=<effort>`, Claude fallback preserves `--effort`, and changing reasoning effort never freezes an implicit CLI-default session onto a hardcoded model ID.
- Add controlled prewarming of recently used trusted agents (`concurrency=2`), bounded `GET /api/coding-agents/catalog?wait_ms=` single-flight waiting, and `catalog.updated` WebSocket broadcasts (explicit `scope`/`entity_id`, non-polluting to `globalRev`, re-hydrated on initial connect and `sync.reset`).
- Unify frontend catalog state into a shared `useCatalogStore` consumed by Composer, `BotDefaultsFields`, and `AgentAccounts`, keyed by `(client, workspaceIdentity, projectId, connectionGeneration)`.
- Redesign `AgentModelPopover` with an Orca-inspired Agent Icon Rail, compact `[Icon] Model` trigger, deduplicated Claude alias presentation, folded legacy models (`More models (N)`), honest loading/signed-out/retry states, always-available custom ID entry for the active agent, and removal of `<details> Advanced` (moving session transport/location/reset into the toolbar overflow menu's "Session runtime settings…").
- Redesign `EffortPopover` with Codex/Antigravity visual polish: dynamic 4-bar intensity trigger icon, friendly localized labels, vertical `menuitemradio` list (`min(100%, 300px)`) with progressive intensity bars, 1-line descriptions, "Follow CLI" choice, canonical weakest-to-strongest ordering, and keyboard/focus/hotkey guards.

## Capabilities

### New Capabilities

_(None — this change modernizes existing catalog and composer control capabilities.)_

### Modified Capabilities

- `multi-cli-runtime-and-catalog`: Upgrade model discovery, persistence, security isolation, live WS synchronization, and multi-transport model/effort execution fidelity across Codex, Claude, Gemini, and Antigravity.
- `t3-composer-attachments-and-controls`: Upgrade the desktop model picker to an Orca-style Agent Rail with legacy folding, alias disambiguation, unified catalog syncing, and a Codex/Antigravity vertical intensity-bar reasoning effort selector while relocating session transport overrides to the toolbar overflow menu.

## Impact

- **Backend**: `packages/memcanvas-server/src/memcanvas_server/coding/catalog/` (replaces `catalog.py`), `coding/{driver.py,runner.py,codex_app_server.py,dialects/{codex.py,claude.py,claude_session.py,gemini.py,antigravity.py}}`, `routers/system.py`, `runtime/{lifespan.py,launch.py,execution.py,event_bus.py}`, `run_manager.py`, `openapi.json`.
- **Frontend**: `apps/desktop/src/stores/useCatalogStore.ts`, `runtime/{runtimeSync.ts,useWorkspaceRuntime.ts}`, `api/{schema.generated.ts,workspaceApi.ts}`, `features/chat/composer/{AgentModelPopover.tsx,EffortPopover.tsx,ComposerToolbar.tsx,ComposerCard.tsx,composer.css}`, `features/bots/BotDefaultsFields.tsx`, `features/settings/AgentAccounts.tsx`.
- **Tests & Tooling**: `tests/test_c0_multi_cli_catalog.py` + new v0.63 backend/security/concurrency suites, `apps/desktop/src/features/chat/composer/composer.test.tsx`, `ThreadComposer.test.tsx`, `c3StreamAndDock.test.tsx`, Playwright E2E fixtures (`codex_cli.py`) and specs (`ui-shell`, `codex-app-server`, `m2-coordination`, `orca-chat`, `p4-full-loop`, `composer-t3`).
