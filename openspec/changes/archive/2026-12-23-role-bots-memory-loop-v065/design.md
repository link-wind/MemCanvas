## Context

MemCanvas `v0.64` (archived at `3cad0b3`) established a daily-driver multi-CLI chat workbench (Codex, Claude Code, Antigravity `agy`, Gemini CLI), provider-reported real context usage (`coding.context_usage`), automatic turn-end project memory (`coding/auto_memory.py` + `forgotten_memories` Re-Add Guard), and a list-first `ProjectMemoryListView`.

Current state & constraints shaping `v0.65` (see [proposal.md](proposal.md) for motivation):
- `workbench_bots` already exists in SQLite (`run_schema.py` + `AGENT_COLUMN_MIGRATIONS` in `schema.py`), rendered in `WorkspaceRail.tsx` and edited via `DeskDialog.tsx`, but `role` is only a 400-char label not injected into `build_coding_task_packet`.
- `analyze_canvas_drift`, `execution_checkouts`, `coordination_tasks`, and `plan_item_attempts` already provide rich local repo/worktree/task truth, yet nothing proactively checks them to surface quiet, deduplicated next-step suggestions.
- `working_nodes` + `forgotten_memories` handle automatic capture and forget/restore, but lack bounded tidy-up ops, zero-LLM decision salvage, and lightweight delta injection (`Ride-Along`) for native-resumed sessions (`session.external_session`).
- `packages/memcanvas-mcp` provides `memcanvas-mcp` (slim & full profiles), yet `codex_app_server.py`, `dialects/claude.py`, and `dialects/acp.py` (`"mcpServers": []`) never deliver host MCP servers into launched CLI sessions.
- `deskModel.ts` and `ResourcePanel.tsx` project `inbox` and `tasks` but expose 12+ raw statuses and lack quiet worker relay separation + foreground auto-ack attention tracking.
- **Hard Architectural Constraints**: All 6 ratchets MUST stay green (`.py`/`.ts` ≤ 350 effective lines, `.tsx` ≤ 400, tests ≤ 800, 0 raw `#hex`, ≤ 6 allowlisted `.css` files, 0 `CustomEvent`, 0 research dependency leaks, OpenAPI & `schema.generated.ts` in sync, 4 lazy chunks isolated). Zero new npm/PyPI dependencies. Zero destructive SQLite migrations.

## Goals / Non-Goals

**Goals:**
- Upgrade `workbench_bots` into lightweight role-specialized Bots (`SOUL` + safety boundaries + 4 templates + bound Skills + in-chat `BotOfferCard`) sharing ONE unified project memory & code-drift graph.
- Deliver a strictly local, read-only `Look Around` patrol (deterministic local sensors + optional read-only CLI check with allowlist & `[[QUIET]]`) producing 1–3 deduplicated `Suggestions`.
- Deliver Orca-inspired, MemCanvas-native memory governance: hash-anchored atomic tidy-up (`L<n>#<hash>`, ≤25% loss cap, protected owner/pinned/secret entries, undo), zero-LLM decision salvage with superseded cross-check, and Ride-Along incremental injection (slash-command safe).
- Deliver unified Host MCP injection (`memcanvas-mcp` auto-enabled + user stdio/HTTP entries) with `ownNames` precedence across Codex, Claude, Antigravity, and Gemini, plus per-session delivered-server tracking.
- Deliver unified 5-state Work Items (`working`/`waiting`/`needs_you`/`done`/`canceled`), quiet `coordinator_only` worker relay, and foreground-visible auto-ack attention state.

**Non-Goals:**
- No embedded browser, Monaco editor, xterm/PTY terminal daemon, SSH/WSL/Docker remote hosts, mobile tunnel, cloud sync, Slack/Linear/GitHub SaaS connectors, or multi-bot group chat rooms.
- No replacement of existing `coordination_tasks`, `orchestration_plans`, or `workbench_tasks` tables — Work Items are a read-model projection over existing tables.
- No LLM calls inside Decision Salvage (`memory_salvage.py`) or deterministic local Look Around sensors.

## Decisions

### 1. Additive SQLite Schema & Migration Strategy
- **Decision**: Keep all database changes strictly additive via `AGENT_COLUMN_MIGRATIONS` in `packages/memcanvas-core/src/memcanvas/storage/schema.py` and idempotent `CREATE TABLE IF NOT EXISTS` statements executed within the existing migration transaction (matching `FORGOTTEN_MEMORY_SQL`).
- **Schema Additions**:
  - `workbench_bots` additive columns:
    - `template_key TEXT` (`coordinator` | `investigator` | `reviewer` | `architect` | `custom` | `NULL`)
    - `soul_markdown TEXT NOT NULL DEFAULT ''` (bounded ≤ 4,000 chars)
    - `safety_boundaries_json TEXT NOT NULL DEFAULT '[]'` (list of explicit boundary strings, max 12)
    - `default_skills_json TEXT NOT NULL DEFAULT '[]'` (list of validated skill IDs/names, max 8)
    - `look_around_focus TEXT NOT NULL DEFAULT ''` (≤ 600 chars)
    - `look_around_enabled INTEGER NOT NULL DEFAULT 0`
  - `bot_suggestions`:
    ```sql
    CREATE TABLE IF NOT EXISTS bot_suggestions (
        id TEXT PRIMARY KEY,
        canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
        bot_id TEXT NOT NULL REFERENCES workbench_bots(id) ON DELETE CASCADE,
        dedupe_key TEXT NOT NULL,
        title TEXT NOT NULL,
        why TEXT NOT NULL,
        ask TEXT NOT NULL,
        source_kind TEXT NOT NULL CHECK(source_kind IN ('code_drift','stale_worktree','idle_item','memory_salvage','patrol')),
        target_ref TEXT,
        status TEXT NOT NULL CHECK(status IN ('open','started','dismissed','expired')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_bot_suggestions_lookup
        ON bot_suggestions(canvas_id, bot_id, status, updated_at DESC);
    ```
  - `memory_tidy_runs`:
    ```sql
    CREATE TABLE IF NOT EXISTS memory_tidy_runs (
        id TEXT PRIMARY KEY,
        canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
        snapshot_rev INTEGER NOT NULL,
        applied_rev INTEGER,
        status TEXT NOT NULL CHECK(status IN ('preview','applied','undone')),
        ops_json TEXT NOT NULL,
        skipped_json TEXT NOT NULL DEFAULT '[]',
        undo_snapshot_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    ```
  - `memory_salvage_state`:
    ```sql
    CREATE TABLE IF NOT EXISTS memory_salvage_state (
        candidate_hash TEXT PRIMARY KEY,
        canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
        status TEXT NOT NULL CHECK(status IN ('offered','restored','dismissed','expired')),
        seen_count INTEGER NOT NULL DEFAULT 1,
        superseded_note TEXT,
        updated_at TEXT NOT NULL
    );
    ```
  - `session_ride_along`:
    ```sql
    CREATE TABLE IF NOT EXISTS session_ride_along (
        id TEXT PRIMARY KEY,
        canvas_id TEXT NOT NULL REFERENCES canvases(id) ON DELETE CASCADE,
        session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('memory_updated','code_drift','handoff','mcp_changed')),
        summary TEXT NOT NULL,
        payload_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        delivered_run_id TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_ride_along_pending
        ON session_ride_along(session_id, created_at) WHERE delivered_run_id IS NULL;
    ```
- **Alternative Considered**: Storing `SOUL` as separate `.md` files on disk like Orca (`~/.orca/bots/<id>/SOUL.md`). Rejected for MemCanvas because MemCanvas already uses a single portable SQLite workspace (`memcanvas.db`) with atomic ZIP backup/restore and per-project isolation; keeping Bot `SOUL` in SQLite preserves zero-config workspace backup/restore and avoids scattering sidecar files across repos.

### 2. Role Bots, SOUL Injection & In-Chat Bot Offer Card
- **Module**: `packages/memcanvas-server/src/memcanvas_server/coding/bot_templates.py` (≤ 180 lines).
  - Curated templates:
    1. `coordinator`: Project Coordinator / Architect (default for project's primary Bot, orchestrates goals & delegates parallel workers).
    2. `investigator`: Bug & Root-Cause Investigator (read-first diagnostics, minimal targeted fixes, regression verification).
    3. `reviewer`: Code & Architecture Reviewer (strictly read-only default permission, checks contractual caveats, diffs & drift).
    4. `architect`: Refactor & Test Engineer (module boundary cleanup, ratchets, test coverage).
  - `build_coding_task_packet(...)` in `coding/packet.py` gains an optional `bot_persona: str = ""` section (`## Active Bot Role & Safety Boundaries`), populated in `runtime/launch.py` when the session belongs to a `workbench_bots` row (`home_session_id` or `workbench_tasks` link). Bound `default_skills` are resolved via existing `coding/skills.py` (strictly read-only, symlink-safe) and listed as available skill paths/titles without bloating the prompt.
  - **Bot Offer Card**: Structured fenced block or explicit server endpoint `POST /api/canvases/{canvas_id}/bots/offer-accept`:
    - Assistant responses may include a strictly validated fenced block ```` ```memcanvas-bot-offer\n{...json...}\n``` ```` (parsed deterministically in `coding/output.py` / `bot_home.py`, schema-validated for `name ≤ 64`, `template_key`, `role ≤ 400`, `soul_markdown ≤ 2000`, `safety_boundaries`, `default_agent`, `default_model`, `default_skills`, stripping any secrets via `auto_memory.unsafe`).
    - UI renders `BotOfferCard.tsx` cleanly below the message prose (with the raw fenced block hidden from prose); clicking「创建并切换」calls `bot_home(action="create", ...)` with explicit human write authorization; clicking「忽略」persists dismissal in local UI state/run metadata. Never auto-creates a Bot without a click.

### 3. Code-Drift-Driven Local Read-Only `Look Around` Patrol
- **Module**: `packages/memcanvas-server/src/memcanvas_server/coding/look_around.py` + `routers/look_around.py`.
- **Two-Layer Design (Deterministic First, Optional Read-Only CLI Second)**:
  1. **Layer 1 — Zero-LLM Deterministic Local Sensors** (always runs in < 200ms, safe on non-Git folders too):
     - Runs `analyze_canvas_drift(...)` -> detects drifted active memory nodes (`source_kind="code_drift"`).
     - Scans `execution_checkouts` (`status='ready'`, `candidate_verified=1`, age > 24h or unmerged) -> `source_kind="stale_worktree"`.
     - Scans active/stalled Work Items (sessions/tasks `working` with no live run for > 24h) -> `source_kind="idle_item"`.
     - Queries `memory_salvage.scan_salvage_candidates(...)` -> if ≥ 1 unreviewed salvage candidate exists, emits 1 consolidated `source_kind="memory_salvage"` suggestion.
  2. **Layer 2 — Optional Read-Only CLI Patrol** (invoked only when user clicks「深度巡检」or enables periodic patrol on a Bot, using `permission_mode="read-only"`):
     - Prompt borrows Orca's `bot-look-around-prompt.ts` discipline: injects `open` / `started` / `dismissed` history lists (fenced as quoted data, never instructions), forbids modifying `MEMORY.md` or any file, restricts commands to read-only inspection (`git status|diff|log|show`, file reads), caps output to ≤ 3 suggestions, and instructs returning only `[[QUIET]]` when nothing actionable exists.
     - Parses structured JSON suggestion items from the reply (or detects `[[QUIET]]` -> zero new suggestions, zero unread notification).
- **Deduplication & Anti-Nag**:
  - Each suggestion has a normalized `dedupe_key` (`source_kind + normalized(target_ref or title)`).
  - Any candidate matching an existing `open`, recent `started` (last 14 days), or `dismissed` row by `dedupe_key` or term Jaccard similarity ≥ 0.65 is suppressed.
  - Hard cap: at most 3 `open` suggestions per Bot at any time.
- **Endpoints**:
  - `GET /api/canvases/{canvas_id}/bots/{bot_id}/suggestions`
  - `POST /api/canvases/{canvas_id}/bots/{bot_id}/look-around` (`mode: "quick" | "deep"`)
  - `POST /api/canvases/{canvas_id}/bots/{bot_id}/suggestions/{suggestion_id}/action` (`action: "start" | "dismiss"`)

### 4. Advanced Memory Governance (Ops + Salvage + Ride-Along)
- **Hash-Anchored Memory Ops (`coding/memory_ops.py`)**:
  - `memory_snapshot(nodes)` assigns `ref = f"L{idx+1}#{sha256(normalized_line)[:4]}"` to every active non-capsule working node.
  - `validate_and_plan_ops(nodes, ops, owner_names)`:
    - Accepts `merge(refs[2..8], keep_ref)`, `retire(ref, reason in {"stale","done","wrong","not-a-lesson"})`, `demote(refs[1..20], topic)`.
    - **Hard Guards**:
      - `is_protected(node)` is True if `node.metadata.get("pinned")`, `node.metadata.get("provenance") == "human_decision"`, `node.kind == "module"`, `is_owner_decision(node.content, owner_names)`, or `auto_memory.unsafe(node.content)`. Protected nodes are ALWAYS skipped (`reason="protected_owner_or_secret"`).
      - Loss cap: `max_loss = max(1, floor(len(snapshot) * 0.25))`; each `retire` costs 1, each `merge` costs `len(refs) - 1`; once `lost + cost > max_loss`, remaining lossy ops are skipped (`reason="loss_cap_25pct"`).
      - No op may touch a ref already consumed by an earlier op, reference an unknown/stale hash, or add brand-new text.
  - **Deterministic Candidate Proposer** (zero-LLM built-in tidy generator for 1-click「整理项目记忆」preview): detects near-duplicate auto-captured nodes (term similarity `0.62..0.85` -> `merge`), long-drifted/missing-file auto-captured nodes (`retire: stale`), and noisy verbose auto-captured notes (`demote`). External MCP / CLI callers can also submit structured ops to the exact same validator!
  - **Transactional Apply & Undo**: Applying stores full pre-change node payloads & archived edge IDs in `memory_tidy_runs.undo_snapshot_json`; `POST /api/canvases/{cid}/memory/tidy/{run_id}/undo` atomically restores archived nodes/edges and reverts merged content (with optimistic revision check).
- **Zero-LLM Decision Salvage (`coding/memory_salvage.py`)**:
  - Scans archived nodes (excluding `forgotten_memories` active tombstones where the user explicitly clicked Forget!) and historical run prompts/answers not currently represented in active memory.
  - Applies bilingual owner-decision regex rules (ZH: `我决定|确定采用|拍板|必须|禁止|统一使用|以后都`; EN: adapted from Orca's `salvageCandidateTest` whole-word boundary rules for `owner`/`decided`/`picked`/`approved by`/`prefer`/`owner rule:`).
  - Cross-checks every candidate against active memory and later runs with `timestamp > candidate.timestamp`: if a later entry shares key terms (`Jaccard >= 0.50`) or references the same file/task ID alongside a reversal cue (`reverted|dropped|instead|superseded|改用|废弃|取消|不再`), attaches `superseded_note` (never auto-dropping the candidate—the owner decides).
  - Limits proposal batches to 20 items (`SALVAGE_LIMIT = 20`, max 240 chars preview) and persists `restored` / `dismissed` state in `memory_salvage_state` keyed by `sha256(date + normalized_text)`.
- **Ride-Along Incremental Injection (`coding/ride_along.py`)**:
  - Producers: `routers/memory_items.py` (when a memory item is added/edited/restored while other active resumed sessions exist on the same canvas), `analyze_canvas_drift` (when newly drifted refs affect a session's bound nodes), and `bot_home` / `orchestration` (when a specialist task finishes with a takeaway).
  - Consumer in `runtime/launch.py`:
    - Only triggers when `resume_session_id` is present AND `not prompt.lstrip().startswith("/")` AND `prompt.strip() != ""`.
    - Pulls up to 5 undelivered `session_ride_along` rows for `session.id`, formats a compact fenced header (`<project-memory-updates> ... </project-memory-updates>`, ≤ 1,200 chars total), prepends it to the outbound turn prompt (NOT mutating `registered.prompt` shown in the user's bubble!), marks `delivered_run_id = run_id` inside the launch transaction, and records `ride_along_count` + summaries in `run.config["ride_along"]` so the UI shows a quiet collapsible badge.
    - Slash commands (`/clear`, `/compact`, etc.) bypass consumption completely, preserving pending rows for the next normal user message.

### 5. Unified Host MCP Delivery (`ownNames` Precedence & Per-Dialect Injection)
- **Storage & Secret Hygiene (`coding/host_mcp.py`)**:
  - Stored in user/workspace settings (`~/.memcanvas/mcp_servers.json` for user-global servers + optional per-workspace enablement in `workspace.json`), NEVER inside Git-tracked repo files.
  - Built-in virtual entry `memcanvas` (enabled by default, toggleable per workspace): resolves the exact local `memcanvas-mcp` command (`sys.executable -m memcanvas_mcp.cli --workspace-dir <ws_dir> --profile slim` in dev, or bundled `memcanvas-sidecar --mcp --workspace-dir <ws_dir> --profile slim` in frozen PyInstaller desktop builds!).
  - User-defined entries support `transport: "stdio"` (`command`, `args`, `env`, `cwd`) or `transport: "http"` (`url`, `headers`), with `enabled: bool` and `scope: "global" | "workspace"`.
  - Secret masking: `env` and `headers` values are stored locally (file mode `0600`), while `GET /api/mcp-servers` returns only key names + `has_value: true` (and `PATCH` preserves untouched secret keys when sent as sentinel/omitted).
- **`ownNames` Detection (`coding/own_mcp_config.py`)**:
  - Pure read-only parser (using Python 3.12 stdlib `tomllib` + `json`, failing open safely on missing/malformed files with a warning):
    - **Codex**: reads `[mcp_servers]` keys from `~/.codex/config.toml` and `<repo_root>/.codex/config.toml`.
    - **Claude Code**: reads `mcpServers` keys from `~/.claude.json` (both top-level and project-scoped entry matching `cwd`), `<repo_root>/.mcp.json`, and `~/.claude/settings.json`.
    - **Gemini CLI**: reads `mcpServers` keys from `~/.gemini/settings.json` and `<repo_root>/.gemini/settings.json`.
    - **Antigravity (`agy`)**: reads `mcpServers` keys from `~/.gemini/antigravity-cli/settings.json` and `<repo_root>/.gemini/settings.json`.
  - Any host server whose name appears in `own_names` is excluded from injection and tagged `status = "shadowed_by_cli"`.
- **Per-Dialect Wire Injection**:
  - **Claude Code (`dialects/claude.py`, `claude_session.py`)**: writes surviving servers to a `0600` temp JSON file `{"mcpServers": {...}}` in a session-scoped temp dir (auto-deleted in `finally` on process teardown) and appends `--mcp-config <tmpfile>` (NEVER `--strict-mcp-config` for normal user sessions, so Claude keeps its own user servers alongside host servers!). Note: catalog probes and `planner_args` continue passing `--strict-mcp-config --mcp-config '{"mcpServers":{}}'` to stay 100% pure!
  - **Codex (`codex_app_server.py`, `dialects/codex.py`)**: injects surviving servers via Codex config overrides (`config={"mcp_servers": ...}` in `thread/start` / `thread/resume` or `-c mcp_servers.<name>.command=...` on argv for `exec`, with non-secret structural fields and env passed cleanly via process env or config table—never logging secrets).
  - **ACP (`dialects/acp.py` for `agy` & `gemini`)**: populates `session_params["mcpServers"]` in `session/new` and `session/load` using the standard ACP `McpServer` schema (`{name, command, args, env: [{name, value}]}` for stdio, `{type: "http", name, url, headers: [...]}` for HTTP).
  - **Per-Session Delivery Tracking**: `RunManager` keeps an LRU-bounded map `delivered_host_mcp[session_id] -> {server_name: config_hash}` (also persisted in `agent_sessions` metadata or in-memory + WS event `mcp.updated`). When a host MCP server is updated/deleted, only sessions whose `delivered_host_mcp` contains that server name receive a `mcp_changed` badge / Ride-Along note; sessions where it was shadowed or ignored are untouched.

### 6. Unified 5-State Work Items, Quiet Relay & Foreground Auto-Ack
- **Projection (`orchestration/work_items.py` + `apps/desktop/src/features/bots/workItems.ts`)**:
  - Deterministic mapping from existing raw statuses to 5 canonical states:
    - `needs_you`: any pending `approval` / `question` / `decision`, or `failed` / `interrupted` / `uncertain` / `awaiting_verification` requiring owner intervention.
    - `working`: active running session or `running` / `claiming` coordination task/attempt.
    - `waiting`: `draft` / `needs_revision` / `ready` / `paused` / `pending` waiting on dependencies or user trigger.
    - `done`: `completed` / `verified` / `finished`.
    - `canceled`: `cancelled` / `archived`.
  - **Quiet Worker Relay**: `coordination_events` messages with `message_type in ("progress", "heartbeat", "agent_qa", "memory_context")` carry `visibility = "coordinator_only"` in `bot_home` projection; only `escalation`, `completion_report` (when task transitions to `done`/`failed`), and live approvals/questions carry `visibility = "user_facing"`.
  - **Foreground Auto-Ack Attention (`apps/desktop/src/stores/useAttentionStore.ts`)**:
    - Tracks `unreadDoneByBot`, `unreadDoneBySession`, and `needsYouByBot` (derived live from unified inbox, never auto-cleared until resolved!).
    - Subscribes to active route (`botId`, `sessionId`, `activeTaskId`) and `document.visibilityState === "visible"` + `document.hasFocus()`:
      - If a `run.completed` / `task.completed` event arrives for the *currently visible & focused* session/task -> auto-ack immediately (0 badge flash).
      - Otherwise increments quiet completion indicator on that Bot/session; switching to it immediately clears `unreadDone`.
    - Zero extra CSS files required: reuse existing semantic tokens in `desk.css` / `chat-tokens.css` (respecting the 6-CSS-file ratchet!).

## Risks / Trade-offs

- **[Risk] Codex `app-server` `thread/start` config schema differences across Codex CLI versions for `mcp_servers`** → **Mitigation**: Validate both `config` dict and CLI `-c` override against local Codex CLI during Phase 4, fail gracefully to `ignored` (noting `host_mcp_ignored` without breaking the turn) if Codex rejects an unsupported server schema, and test thoroughly with stub + live Codex CLI.
- **[Risk] PyInstaller frozen sidecar invoking `memcanvas-mcp` subprocess** → **Mitigation**: Expose a lightweight `--mcp` dispatch branch in the existing sidecar entrypoint (`memcanvas-sidecar --mcp --workspace-dir ... --profile slim`) so packaged `.app` builds never depend on a system Python/uv installation to run `memcanvas-mcp`!
- **[Risk] `Look Around` deep CLI patrol accidentally modifying files or hanging** → **Mitigation**: Enforce `permission_mode="read-only"` at launch, enforce an explicit hard timeout (60s), cap concurrency to 1 patrol per workspace, forbid `MEMORY.md` edits in prompt & sandbox, and let Quick Patrol run 100% deterministically in < 200ms without spawning any CLI.
- **[Risk] Ride-Along injecting stale context or breaking slash commands** → **Mitigation**: Strictly guard on `resume_session_id is not None` and `not prompt.lstrip().startswith("/")`, cap serialized Ride-Along payload at 1,200 chars, keep original user bubble text clean, and mark delivered atomically inside the launch transaction.
- **[Risk] Frontend/backend line-count and CSS ratchets (`≤ 350/400` lines, `≤ 6` CSS files, `0` raw hex)** → **Mitigation**: Keep every new feature in small, single-responsibility modules (`bot_templates.py`, `look_around.py`, `memory_ops.py`, `memory_salvage.py`, `ride_along.py`, `host_mcp.py`, `own_mcp_config.py`, `work_items.py`; frontend `BotOfferCard.tsx`, `SuggestionsCard.tsx`, `MemoryTidyDrawer.tsx`, `MemorySalvageDrawer.tsx`, `HostMcpSettingsCard.tsx`, `useAttentionStore.ts`), reuse Tailwind utility classes + semantic tokens in existing CSS files, and run `scripts/ratchets/run_all.py --require-dist` after every phase.

## Migration Plan

1. **Zero-Destructive DB Upgrade**: Existing `memcanvas.db` workspaces upgrade automatically on open via `AGENT_COLUMN_MIGRATIONS` and `CREATE TABLE IF NOT EXISTS`. Existing coordinator Bots (`Scout`) default cleanly to `template_key='coordinator'` with empty `soul_markdown` (falling back to template defaults at compile time without overwriting user-edited `role`).
2. **Rollback Safety**: Because all schema additions are additive columns/tables and `v0.64` behavior remains intact when new fields are empty (`look_around_enabled=0`, no custom host MCP entries), reverting to `v0.64` loses zero existing canvases, sessions, runs, or memories.
3. **Phased Delivery**: Implement in 5 cleanly gated phases (Phase 1: Role Bots + Offer Card; Phase 2: Local Read-Only Look Around + Suggestions; Phase 3: Memory Ops + Zero-LLM Salvage + Ride-Along; Phase 4: Host MCP Delivery + `ownNames`; Phase 5: 5-State Work Items + Quiet Relay + Auto-Ack + Dual-Theme Visual QA + Isolated macOS Build).
