## Context

See `proposal.md` for motivation and observed user defects. This design incorporates all four P0 findings (`S1`–`S4`) and eight P1/P2 findings (`C1`–`C3`, `R1`–`R2`, `U1`, `A1`–`A2`) from the independent architecture and security review against MemCanvas (`426fef2`) and Orca (`a7598f09`).

MemCanvas runs a single Python FastAPI backend (`memcanvas-server`) serving a React + Zustand + Tailwind desktop client over HTTP + a single revisioned WebSocket event hub (`WebSocketEventHub` / `RevisionClock`), enforced by six architecture ratchets (`max-lines` ≤ 350 for Python/TS and ≤ 400 for TSX, 0 `CustomEvent`, 0 hot Map whole-table subscriptions, 0 new CSS files, 0 raw `#hex`, OpenAPI/TS zero drift, and 4 lazy heavy bundles).

## Goals / Non-Goals

**Goals:**
- Automatically surface each user's real signed-in CLI models and effort capabilities across Codex, Claude Code, and Antigravity without manual refresh clicks or stale hardcoded fallbacks.
- Maintain strict process isolation, account-identity boundaries, and project-to-project isolation so probes never touch repository configs, never execute untrusted workspace `cli_override` binaries, never create orphan Gemini sessions, and never leak private models across accounts or projects.
- Guarantee 1:1 fidelity between UI selection, persisted session/bot config, and actual CLI argv / RPC frames across all transports (`app-server`, `exec`, bidirectional Claude, fallback Claude, ACP).
- Deliver a quiet Orca-grade Agent Rail model picker and a Codex/Antigravity vertical intensity-bar effort menu shared across Composer, Bot defaults, and Settings accounts via one reactive store.

**Non-Goals:**
- Standalone probe sessions for Gemini CLI (explicitly prohibited because Gemini ACP `session/new` creates non-deletable sessions).
- Automatic probing of workspace `cli_override`, `dsh` (`npx --yes`), or `custom` arbitrary command drivers.
- Building a separate WebSocket bus or reading raw macOS Keychain secrets.
- Merging Antigravity model variants into synthetic effort buckets in v0.63 (deferred until a verified bidirectional `(model, effort) -> variant_id` mapping exists).

## Decisions

### 1. Package Layout & Single-Reader Probe Architecture
Convert `packages/memcanvas-server/src/memcanvas_server/coding/catalog.py` directly into package `coding/catalog/` (removing `catalog.py` so there is no module/package shadowing while keeping `from memcanvas_server.coding.catalog import ...` intact):
- `catalog/__init__.py`: public exports.
- `catalog/models.py`: Pydantic models (`EffortOption`, `AgentModelOption`, `AgentModelCatalogEntry`), canonical effort ordering (`none/off < minimal < low < medium < high < xhigh < max < ultra < persistent`, preserving unknown values in place), Claude alias normalization/disambiguation, and Codex superseded legacy classification (following Orca `legacy-agent-models.ts`). `efforts` is derived one-way from `effort_options` so the two never drift.
- `catalog/identity.py`: allowlisted per-agent probe environment builder, account classifier (unifying `codex.py` and catalog for ChatGPT / API Key / `requiresOpenaiAuth: false` custom provider / signed_out), and SHA-256 `inputStamp` computation.
- `catalog/persistence.py`: user-private SQLite cache at `~/.memcanvas/model-catalog-v2.sqlite3` (overridable via `MEMCANVAS_MODEL_CACHE_PATH` for isolated tests), directory mode `0700`, file mode `0600`, row-level ACID transactions per catalog identity (eliminating multi-process JSON read-modify-write lost updates).
- `catalog/service.py`: layered catalog manager with `generation` / `catalog_epoch` / `revision` guards, single-flight dedupe, bounded `wait_ms` waiting (total HTTP budget, never cancelling shared probe on client disconnect/timeout), controlled prewarm of recently used trusted agents (`Semaphore(2)`), and explicit WS `catalog.updated` publishing.
- `catalog/probes/{process.py,codex.py,claude.py,antigravity.py}`: shared subprocess runner with empty temp `cwd` outside any project tree, bounded frame/total output caps, guaranteed process-group cleanup, and a single stdout reader loop (or serial Codex RPC) so coroutines never contend on one `StreamReader`.

*Alternative considered*: Keeping a single `catalog.py` or a single JSON cache file. Rejected due to 350-line ratchet pressure, package shadowing, and multi-process lost-update races on JSON rewrites.

### 2. Two-Layer Isolation: Account Base Catalog vs. Project Runtime Observations
- **Account-level base catalog** accepts only trusted standalone probe results and is eligible for controlled SQLite persistence.
- **Project-level runtime observations** (from active sessions, including Gemini ACP, project-configured Claude gateways, or explicitly launched sessions) are stored strictly in memory keyed by `(workspace_id, project_id, agent_id, account_key, transport)`. They never overwrite the account base catalog and never bleed across projects.
- **Probe environment allowlist**: Instead of inheriting full `os.environ` via `checkout_environment()`, probes build a minimal environment containing only OS basics (`PATH`, `HOME`, `USERPROFILE`, `LANG`, `LC_ALL`, `TMPDIR`, `TEMP`, `TMP`, `XDG_*`, `SystemRoot`) plus the specific agent's own config/auth/endpoint variables (stripping `NODE_OPTIONS`, `PYTHONPATH`, `GIT_*`, and cross-provider keys).
- **Per-CLI probe rules**:
  - **Codex**: `codex -c project_root_markers=[] -c approval_policy=on-request -c features.plugins=false app-server --listen stdio://` in empty temp `cwd`. Calls `initialize`, `initialized`, `account/read {refreshToken: false}`, `config/read`, paginated `model/list` (`includeHidden: false`), plus `models_cache.json` freshness heuristic for offline bundled-list detection.
  - **Claude**: `claude -p --input-format stream-json --output-format stream-json --verbose --strict-mcp-config --mcp-config '{"mcpServers":{}}' --no-session-persistence --setting-sources user` sending only `list_models`, `get_settings`, and `initialize` `control_request`s — never sending any `user` message and never falling back to a non-strict-MCP command.
  - **Antigravity (`agy`)**: `agy models` parsing `<id>\t<name>` while preserving exact runnable variant IDs without synthetic effort fabrication.
  - **Gemini**: No standalone session probe (`status="unavailable", error="session_required"` until observed in a real user session via `acp.py`). Account checks remain `initialize` + `NO_BROWSER=true`.
- **Workspace `cli_override` boundary**: Never auto-executed by startup prewarm, passive `GET /catalog`, full `POST /refresh`, or single-agent `POST /refresh` (`status="unavailable", error="override_blocked"`). `dsh` and `custom` are likewise excluded from auto-probing.
- **macOS Keychain & `inputStamp` safety**: Never read raw Keychain items. Compute `inputStamp` from executable realpath+inode+mtime_ns+size, agent config/auth files (`config.toml`, `auth.json`, `model_catalog_json`, `settings.json`, `.credentials.json`, `gateway-models.json`), hashed allowlisted provider env vars, and probe/schema version. When auth continuity cannot be cryptographically verified from files (e.g., Claude using macOS Keychain without verifiable account digest), persisted rows are marked unverified and revalidated via probe before exposing private entries as `ready`. Never persist raw tokens, emails, auth payloads, or error dumps.

### 3. Monotonic Revisions & Non-Polluting WebSocket Synchronization
- Three distinct version markers prevent stale overwrites:
  1. `generation` (internal monotonic counter per key): incremented whenever input stamp or account changes; stale probes cannot commit on completion, and `_pending` cleanup checks identity before popping.
  2. `catalog_epoch` (server-instance/catalog lifecycle UUID or random int): separates restarts and workspace switches.
  3. `revision` (monotonic int per catalog identity): carried in both HTTP and WS payloads so the frontend only accepts `incoming.revision >= current.revision` within the same `catalog_epoch`.
- WS broadcast explicitly sets `{"event_type": "catalog.updated", "scope": "workspace", "entity_id": entry.agent_id, "project_id": project_id, "canvas_id": None, "payload": {"entry": public_entry}}`.
- In `runtimeSync.ts`, `catalog.updated` advances WS `cursor` and notifies dedicated catalog listeners **without incrementing `globalRev`**, preventing unrelated canvas/task HTTP snapshots from being spuriously rejected.
- `useWorkspaceRuntime.ts` re-hydrates the catalog on initial WS connect (closing the pre-WS race window) and on `sync.reset`.
- `apps/desktop/src/stores/useCatalogStore.ts` stores entries keyed by `(client, workspaceIdentity, projectId, connectionGeneration)` with per-agent selectors so `runtimeSync` stays decoupled from heavy feature components and updating one agent does not re-render unrelated consumers.

### 4. Execution Fidelity & Default-Model Separation
- Replace single-value `DriverCapabilities.effort_transport` with tuple `effort_transports: tuple[CodingTransport, ...]`.
  - Codex declares `("app-server", "stream-json")` and passes `-c model_reasoning_effort=<effort>` on `exec` (including `resume`, `--skip-git-repo-check`, and `-i` attachments).
  - Claude shares `--effort <level>` validation/construction across both `ClaudeSession` and single-direction fallback `claude.py` (preserving the "never replay after user input" guard).
  - `codex_app_server.py` distinguishes requested vs. resolved effort in run summaries.
- Strictly separate `model` (explicit user choice; `""`/`null` means follow CLI default), `configured_model` (derived from CLI config), and `resolved_model` (actual model reported at runtime).
  - `EffortPopover` saves `{ executor, model, reasoning_effort }` using the original `model` prop (preserving `""` when following CLI default).
  - `launch.py` / session update endpoints distinguish omitted fields from explicit reset-to-default so clearing model or effort works reliably.
  - `BotDefaultsFields.tsx` shares the same model-resolution helper, preserves custom model input focus during async catalog updates, and never inherits another model's efforts for an unrecognized custom ID.

### 5. UI/UX: Orca Agent Rail + Codex/Antigravity Vertical Effort Menu + Session Runtime Settings
- **Model Picker**:
  - Compact trigger: `[AgentIcon] GPT-6.3-Astra` (explicit), `[AgentIcon] GPT-6.3-Astra · 默认` (follow CLI & resolved), `[AgentIcon] CLI 默认` (unresolved), with full `aria-label`.
  - Popover (`min(100%, 360px)`): 38px left Agent Icon Rail (highlights matching agents during search; clicking switches browsed tab only, persisting only when choosing a model or agent default) + right pane with borderless search, quiet refresh icon, zero `精选`/`默认` clutter, trailing `✓`, folded `更多模型 (N) ›` (keeping active legacy/custom model visible), Claude alias preservation + muted `detail` disambiguation, and always-visible custom model action for the active agent when query doesn't exact-match.
  - Remove `<details> 高级选项` from `AgentModelPopover`; leave a quiet footer action `管理本机 Agent…`.
- **Session Runtime Settings (Solution C)**:
  - Add a compact `会话运行设置…` item inside the existing toolbar `...` / overflow menu (or dedicated small popover opened from it) containing Transport (`自动 / App Server / exec / ACP`), Execution location (`自动 / 本机工作区 / 隔离工作树`), `恢复自动`, and "applies next turn" hint — preserving all session-level workflows without introducing global-vs-session precedence conflicts.
- **Effort Selector**:
  - Trigger: custom 4-bar `<EffortBars />` SVG (`currentColor`, `aria-hidden`) reflecting intensity (`none` hollow/off → 1..4 lit bars) + localized short label.
  - Popover (`min(100%, 300px)`, scrollable, `role="menu"` / `menuitemradio`, full keyboard navigation, auto-scroll active item into view, focus return to textarea): header `思考深度`, "跟随 CLI" option, each advertised effort ordered by `EFFORT_ORDER` with bars + localized label + 1-line description (CLI description first, curated zh/en fallback) + trailing `✓`.
  - Switching models preserves the same effort if supported, otherwise resets to the new model's default (never silently bumping to a higher cost tier). Guard `ComposerCard.tsx` `Cmd/Ctrl+Shift+E` hotkey when no efforts are supported.

## Risks / Trade-offs

- **[Risk] Codex `-c` flag is marked deprecated in `codex-cli 0.177.4`** → Mitigation: add explicit offline argv tests for `exec` + `resume` + folder + image modes, and centralize the flag in `CodexAdapter` so future CLI flag renames touch one helper.
- **[Risk] Old desktop clients or stale fixtures still expect `source: "fallback"`** → Mitigation: regenerate OpenAPI + `schema.generated.ts` atomically, add defensive frontend normalization if an older backend ever returns `"fallback"` (treating it as unverified/non-live), and migrate all offline test fixtures (`codex_cli.py`, `test_c0_multi_cli_catalog.py`, Vitest/E2E) to supply deterministic fake CLI responses rather than relying on host credentials.
- **[Risk] macOS Keychain Claude auth cannot be verified from file stat alone** → Mitigation: never read Keychain secrets; mark Keychain-backed persisted rows unverified across restarts and revalidate via the ~400ms zero-chat probe before presenting them as `ready`.
- **[Risk] Prewarm running on cold start could briefly spike CPU if many CLIs are installed** → Mitigation: prewarm only recently used / preferred trusted agents with `Semaphore(2)`, never blocking server startup or user sends.

## Migration Plan

Execute in 5 incremental, independently reviewable phases on top of archived `v0.62` (`426fef2`):
1. **Phase 1**: Catalog contract v2, execution fidelity fixes (`effort_transports`, Codex `exec`, Claude fallback, R2 default-model preservation, `BotDefaultsFields` fix), OpenAPI + TS sync.
2. **Phase 2**: Modular `coding/catalog/` package with sanitized allowlist env, Codex/Claude/Antigravity probes, Gemini session-only boundary, `cli_override` block, and unified account classification.
3. **Phase 3**: User-private SQLite persistence + `inputStamp` + Keychain guard + `generation/epoch/revision` + `wait_ms` + WS `catalog.updated` + `sync.reset` re-hydration + shared `useCatalogStore` + controlled prewarm.
4. **Phase 4**: Orca Agent Rail model picker, Codex/Antigravity vertical intensity-bar effort menu, Session Runtime Settings in toolbar overflow, and unified consumption across Composer/Bot/Settings.
5. **Phase 5**: Full security/concurrency/offline/multi-project regression matrix, dual-theme visual verification (`1440×900`, `1024×680`, `320×680`), 6/6 architecture ratchets, strict OpenSpec validation, and isolated macOS `.app`/`.dmg` build + verification report.
