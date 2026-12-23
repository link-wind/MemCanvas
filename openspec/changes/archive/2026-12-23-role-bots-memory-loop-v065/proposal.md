## Why

With `v0.64`, MemCanvas delivers a daily-driver multi-CLI chat experience (Codex, Claude Code, Antigravity, Gemini), real provider-reported context windows, and zero-friction automatic turn-end project memory. However, three structural gaps keep it from becoming a lightweight, self-reinforcing personal engineering workbench:
1. Existing `workbench_bots` are just named sessions—their `role` is never injected as a structured `SOUL` or safety boundary, they have no role templates, default Skills, or in-chat creation offer, and users must still manually poll for drifted memories or stalled worktrees.
2. Automatic project memory currently only appends/updates; over weeks of coding it needs safe, bounded tidy-up (`merge`/`retire`/`demote`), zero-LLM salvage of accidentally retired owner decisions, and non-intrusive incremental delivery (`Ride-Along`) into already-resumed CLI threads.
3. MemCanvas ships `memcanvas-mcp` yet never delivers it (or user-configured host MCP servers) to the local CLIs it launches, and parallel worker states remain fragmented across 12+ raw statuses with no foreground-visibility auto-ack to prevent badge fatigue.

Our explicit goal for `v0.65` is **"20× lighter than Orca, deeply powered by shared project memory and code drift"**: adopt only the five highest-leverage Orca workflow engines that compound with MemCanvas's shared project memory graph, while strictly rejecting Orca's heavy IDE/infrastructure surface.

## What Changes

1. **Role-Specialized Project Bots & In-Chat Bot Offer Card**:
   - Extend `workbench_bots` with additive columns (`template_key`, `soul_markdown`, `safety_boundaries_json`, `default_skills_json`, `look_around_focus`, `look_around_enabled`) and 4 curated local coding templates (`coordinator`, `investigator`, `reviewer`, `architect`) plus custom roles.
   - Compile the active Bot's `SOUL` responsibility, safety boundaries, and bound `$skill` directives into `build_coding_task_packet` while keeping ALL Bots on the project sharing ONE unified project memory and code-drift graph.
   - Add an in-chat **Bot Offer Card** (`BotOfferCard`) allowing one-click specialist Bot creation/switching directly from conversation suggestions without filling out manual setup forms.
2. **Code-Drift-Driven Local Read-Only `Look Around` Patrol & Quiet `Suggestions`**:
   - Add a local, strictly read-only `Look Around` patrol engine (on-demand trigger + optional quiet background cadence, zero external SaaS connectors) fusing MemCanvas's deterministic local sensors (Git `code_ref` drift, stale/idle items, unmerged verified worktrees, pending decision salvage) with an optional read-only CLI inspection pass enforcing a strict read-only command allowlist and `[[QUIET]]` silence marker.
   - Persist 1–3 structured one-click `Suggestions` (`title`, `why`, `ask`, `source_kind`, `target_ref`) in SQLite (`bot_suggestions`), deduplicated against `open` / `started` / `dismissed` history so dismissed or already-started items are never repeated in any wording; stay completely silent when nothing needs attention.
3. **Advanced Project Memory Governance (Hash-Anchored Ops Tidy-Up, Zero-LLM Decision Salvage, Ride-Along)**:
   - **Hash-Anchored Memory Ops**: Snapshot active memory items with `L<n>#<4-char-sha256>` anchors and validate atomic `merge`, `retire`, and `demote` operations one by one with a hard **≤ 25% loss cap** per run, ironclad protection for pinned items, `human_decision` provenance, owner-decision statements, and secret-like content, plus undoable audit records (`memory_tidy_runs`).
   - **Zero-LLM Decision Salvage**: Pure deterministic detector scanning archived/superseded memory items and run history for owner-made decisions (ZH + EN patterns), cross-checking against newer memory/turns to flag possible superseding facts without guessing, and presenting up to 20 word-for-word 1-click restore candidates in the list-first Project Memory view.
   - **Ride-Along Incremental Context**: Queue compact incremental memory updates, code-drift alerts, or specialist handoff notes for active native-resumed sessions (`session_ride_along`) so they ride along once on the next ordinary user message—never spawning extra LLM turns and strictly skipping slash commands (`/clear`, `/compact`, etc.) without losing the queued note.
4. **Unified Host MCP Delivery (`memcanvas-mcp` Auto-Injection + `ownNames` Precedence)**:
   - Add a local Host MCP Registry (auto-enabling a project-scoped `memcanvas` MCP server plus user-configured stdio/HTTP MCP servers via a compact `SettingsGroup` card in Settings, never exposing secret env values in API responses or logs).
   - Inspect each target CLI's own MCP config (`~/.codex/config.toml` & `.codex/config.toml`, `~/.claude.json` & `.mcp.json`, `~/.gemini/settings.json`, `~/.gemini/antigravity-cli/settings.json`) before launch so user-defined same-named servers ALWAYS win (`ownNames` precedence).
   - Inject surviving host MCP servers natively per dialect: Claude `--mcp-config <0600 temp file>`, Codex `-c mcp_servers.<name>=...` / App Server config, and ACP (`agy` / `gemini`) `session/new` / `session/load` `mcpServers` array.
   - Track per-session `delivered_host_mcp_servers` so editing or removing a host MCP server only flags sessions that actually received that server.
5. **Unified 5-State Work Items (`Item`), Quiet Worker Relay & Foreground Auto-Ack Attention**:
   - Project all Bot work (coordination tasks, linked worker sessions, legacy plans) into 5 clean states (`working`, `waiting`, `needs_you`, `done`, `canceled`) while preserving full backward compatibility with existing SQLite tables.
   - Route intermediate worker chatter (`progress`, auto-relayed `agent_qa`, `memory_context`) quietly to the coordinator without flashing unread badges; surface only true `needs_you` interactions (approvals, questions, escalations) and completed/failed deliverables.
   - Add an anti-noise attention policy with foreground-visibility auto-ack so panes/sessions the user is currently viewing never flash redundant unread dots or alerts.

### Explicit Non-Goals (Keeping MemCanvas 20× Lighter Than Orca)

To preserve MemCanvas's fast startup (~50 MiB `.app`), clean 3-pane shell, and 6/6 architecture ratchets, `v0.65` explicitly **excludes**:
- Embedded Chromium browser / CDP automation, Monaco code editor, or embedded xterm/PTY terminal daemon;
- Remote hosts (SSH / WSL / Docker), mobile pairing / tunnel / push relay, or cloud team sync / workspace sharing;
- External SaaS connectors (Slack, Linear, Jira, GitHub cloud polling) — `Look Around` operates strictly on local repo/Git/worktree/memory signals;
- Full multi-bot group chat rooms with `@bot` fan-out loops (deferred to a future iteration only if single-coordinator + specialist Bots prove insufficient).

## Capabilities

### New Capabilities

- `role-bots-and-look-around`: Role-specialized project Bots (`SOUL` responsibility & safety boundaries, 4 curated coding templates, default CLI/model/Skills binding, in-chat Bot Offer Card) and code-drift-driven local read-only `Look Around` patrol with deduplicated quiet `Suggestions`.
- `memory-governance-and-ride-along`: Hash-anchored atomic memory tidy-up ops (`merge`/`retire`/`demote`, ≤25% loss cap, owner-rule/secret protection, undo), zero-LLM decision salvage with superseded cross-check, and Ride-Along incremental delta injection for native-resumed sessions.
- `host-mcp-delivery`: Unified host MCP server registry with automatic project-scoped `memcanvas-mcp` delivery, `ownNames` CLI precedence, native Codex/Claude/Antigravity/Gemini wire injection, and per-session delivered-server change tracking.
- `work-items-and-quiet-attention`: Unified 5-state Work Item projection (`working`/`waiting`/`needs_you`/`done`/`canceled`), quiet worker-to-Bot relay, and foreground-visibility auto-ack attention badges.

### Modified Capabilities

- `conversational-turn-stream-and-dock`: Render in-chat Bot Offer Cards, subtle Ride-Along delivery indicators, and one-click `Suggestions` dispatch integration without adding persistent chat chrome.
- `multi-cli-runtime-and-catalog`: Accept resolved Host MCP delivery sets and Bot `SOUL` / default Skill context across Codex, Claude, Antigravity, and Gemini session launches while respecting `ownNames` precedence.

## Impact

- **Dependencies**: Zero new npm or PyPI dependencies required (`tomllib` is in Python 3.12 stdlib; UI uses existing Base UI primitives, Lucide icons, and semantic CSS tokens).
- **SQLite Storage (Additive, Zero-Breakage)**: New additive columns on `workbench_bots` via `AGENT_COLUMN_MIGRATIONS` plus 4 additive tables (`bot_suggestions`, `memory_tidy_runs`, `memory_salvage_state`, `session_ride_along`) and host MCP workspace/user config storage.
- **Backend (`packages/memcanvas-core`, `packages/memcanvas-server`)**: New focused modules (`coding/bot_templates.py`, `coding/look_around.py`, `coding/memory_ops.py`, `coding/memory_salvage.py`, `coding/ride_along.py`, `coding/host_mcp.py`, `coding/own_mcp_config.py`, `orchestration/work_items.py`), targeted hooks in `bot_home.py`, `packet.py`, `runtime/launch.py`, `runtime/execution.py`, `codex_app_server.py`, `dialects/{codex,claude,claude_session,acp}.py`, and new REST routes synced to `openapi.json` & `schema.generated.ts`.
- **Frontend (`apps/desktop`)**: Role template picker & `SOUL`/Skills editor in `DeskDialog` / `BotDefaultsFields`, `BotOfferCard.tsx`, quiet `SuggestionsCard.tsx` & unified 5-state `ResourcePanel` / `WorkspaceRail` attention (`attention.ts`), Tidy-Up preview/undo & Salvage drawer in `ProjectMemoryListView.tsx`, and Host MCP `SettingsGroup` card in `SettingsPanes.tsx` — strictly adhering to all 6 architecture ratchets (`.py`/`.ts` ≤ 350, `.tsx` ≤ 400, 0 raw `#hex`, ≤ 6 CSS files, 4 lazy chunks intact).
