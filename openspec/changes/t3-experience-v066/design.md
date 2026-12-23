## Context

See [proposal.md](./proposal.md) for motivation and scope. MemCanvas runs on a lightweight Tauri v2 + Python/FastAPI + SQLite stack with 6 enforced architecture ratchets (`scripts/ratchets/run_all.py --require-dist`):

1. `max-lines`: `.py`/`.ts` ≤ 350 effective lines, `.tsx` ≤ 400, tests ≤ 800, 0 new grandfathered files.
2. `frontend-boundaries`: 0 `mc:` `CustomEvent`s, 0 whole-map Zustand subscriptions to `runsById` or `sessionsById`.
3. `package-boundaries`: 0 research-dependency leaks into `packages/`.
4. `ui-design`: 0 raw `#hex` literals outside `app.css` & canvas colors, strictly frozen to the 6 allowlisted `.css` files (`app.css`, `desk.css`, `chat-tokens.css`, `composer.css`, `coordination.css`, `settings.css`).
5. `openapi`: `packages/memcanvas-server/openapi.json` and `apps/desktop/src/api/schema.generated.ts` strictly synchronized.
6. `bundle-chunks`: `RepoPage`, `TaskPlanWorkbench`, `vendor-flow`, `vendor-elk` remain strictly lazy-loaded; `index` HTML entry static closure remains lean (~240 KiB gzip).
7. **6-Domain Router Invariant (`test_r2_architecture.py`)**: All new HTTP endpoints MUST mount as sub-routers inside the existing 6 domain routers (`routers/system.py` for provider instances/accounts, `routers/sessions.py` -> `routers/session_history.py` for handoff/checkpoint/rewind). Never register new top-level routers in `app.py`.

## Goals / Non-Goals

**Goals:**
- Multi-account provider instances (`ProviderInstanceId`) with isolated credentials, Codex mid-thread hot-swap via Shadow `CODEX_HOME`, Antigravity `0o700` file-storage isolation + `BROWSER` OAuth capture + `agy usage` quota probe, and Claude `CLAUDE_CONFIG_DIR` (never touching `HOME` on macOS).
- Protocol hardening for Codex App Server (`granular` approval policy + explicit `collaborationMode`) and Antigravity ACP (`fs: {readTextFile: true, writeTextFile: false}` with sandboxed `fs/read_text_file` handler + `geminiPromptUsage` accounting).
- Deterministic zero-LLM cross-CLI context handoff fixing `A → B → A` amnesia, with dynamic window budgeting, 7-level priority packing, two-phase delivery, overflow auto-handoff, and `memcanvas_thread_read` in both `full` and `slim` `memcanvas-mcp` profiles.
- Hidden-ref Git per-turn checkpoints (`refs/memcanvas/checkpoints/...`), hardened Git subprocesses, atomic `.removing-*` worktree cleanup, and 3-invariant atomic file+chat rollback with worktree-gated confirmation UI.
- 60fps streaming isolation, block-split persistent Markdown + lazy incremental syntax highlighting, zero-render DOM elapsed timers, `IntersectionObserver` animation pausing, turn top-anchoring, 40px hysteresis follow, zero-render split-DOM fisheye minimap, native `CSS.highlights` `Cmd+F` search with `beforematch` unfold, long user bubble auto-fold, and zero-interruption composer guards.

**Non-Goals:**
- Rewriting MemCanvas to Electron or Node/Effect-TS (strictly retain Tauri v2 + Python + SQLite).
- LLM-based summarization for cross-CLI handoff (must remain deterministic and zero-LLM).
- Modifying `/Applications/MemCanvas.app`, `target/role-bots-v065`, or user data outside the isolated `target/t3-experience-v066` build directory.
- Re-introducing hardcoded model context window lookup tables.

## Decisions

### 1. Multi-Account Provider Instances & Protocol Hardening (Phase 1)

- **Instance Registry & Zero-Migration Compatibility**:
  - Store non-default provider instances in `~/.memcanvas/provider-instances.json` (or under the server's user config dir alongside `coding_preferences.json`, chmod `0o600` on POSIX, keeping tests isolated via `MEMCANVAS_CONFIG_DIR` / `state.config_dir`).
  - Every driver has an implicit default instance whose `id == driver_id` (`"codex"`, `"claude"`, `"agy"`, `"gemini"`). Non-default instances use `f"{driver_id}:{slug}"` (validated by strict regex `^[a-z][a-z0-9_-]*:[a-z0-9][a-z0-9_-]{0,31}$`).
  - `AgentSessionRecord` and `AgentRunRecord` carry optional `provider_instance_id` (via additive SQLite column migration `agent_sessions.provider_instance_id TEXT` and `config["provider_instance_id"]`; when `NULL`, defaults to `executor` / `coding_agent`).
  - `continuation_key`: all Codex instances share `continuation_key = "codex"` (because Shadow `CODEX_HOME` shares `sessions/` and `sqlite/`), while non-Codex non-default instances use `continuation_key = instance_id` (since Antigravity/Claude store threads per isolated data dir).
- **Codex Shadow `CODEX_HOME`**:
  - Each non-default Codex instance gets `<config_dir>/instances/codex/<sha256_16>/` (`0o700`).
  - Symlink shared directories (`sessions`, `sqlite`, `skills`, `worktrees`, `logs`) from the base `~/.codex` (creating targets if missing) and export `CODEX_HOME=<shadow_dir>` + `CODEX_SQLITE_HOME=<base_codex>/sqlite`.
  - Keep `auth.json` and `models_cache*.json` strictly inside `<shadow_dir>` (never symlinked to `~/.codex`), plus copy/link read-only `config.toml` only when absent or via isolated copy.
  - Because `sessions/` and `sqlite/` are shared, switching from `codex` to `codex:work` mid-thread shares `continuation_key="codex"` and seamlessly executes native `thread/resume`!
- **Antigravity (`agy`) Per-Profile Isolation**:
  - Each non-default `agy` instance gets `<config_dir>/instances/agy/<sha256_16>/` (`0o700`) with subdirs `gemini/` and `antigravity-acp/`.
  - Launch & probe args append `--gemini-dir <dir>/gemini --app-data-dir <dir>/antigravity-acp` (when supported / for non-default instances), and inject env `AGY_ACP_FORCE_FILE_STORAGE=1`, `AGY_CLI_FORCE_FILE_TOKEN_STORAGE=1`, `SSH_CONNECTION=127.0.0.1 0 127.0.0.1 0`, `NO_BROWSER=true` (probes/runs).
  - Interactive login endpoint (`POST /api/coding-agents/instances/{instance_id}/login`): spawns `agy login` (or `codex login` / `claude auth login`) with an executable `0o700` temp helper script set as `BROWSER` that writes the captured OAuth URL to a temp file and returns it to the desktop app (which opens it via Tauri `openExternalUrl` / browser), avoiding rogue background browser grabs.
  - Quota probing runs `agy usage` (in the instance's isolated env/dirs with short 6s timeout), parsing structured or textual quota windows into `AgentAccount.usage`.
- **Claude Code Per-Profile Isolation**:
  - Each non-default Claude instance gets `<config_dir>/instances/claude/<sha256_16>/` (`0o700`) passed via `CLAUDE_CONFIG_DIR` (NEVER overriding `HOME` on macOS, so Keychain & system tools remain intact), stripping nested env vars (`CLAUDECODE`, `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_CODE_SESSION_ID`).
- **3-Tier Reconcile & Router Mounting**:
  - Mount `routers/provider_instances.py` inside `routers/system.py`:
    - `GET /api/coding-agents/instances` (lists default + custom instances with masked metadata)
    - `POST /api/coding-agents/instances` (creates non-default instance)
    - `PATCH /api/coding-agents/instances/{instance_id}` (renames label / default status)
    - `DELETE /api/coding-agents/instances/{instance_id}` (refuses default instances, removes isolated dir safely)
    - `GET /api/coding-agents/instances/{instance_id}/account` (`Cache-Control: no-store`, probes account + quota in instance env)
    - `POST /api/coding-agents/instances/{instance_id}/login` (starts interactive login with OAuth URL capture)
  - Extend `catalog_identity(driver, instance=...)` and `AgentModelCatalogEntry` with `provider_instance_id` so caches never collide across accounts.
- **Protocol Hardening**:
  - **Codex App Server (`codex_app_server.py`)**:
    - For `permission == "auto"` (workspace-write auto): use granular `approvalPolicy` object (or accept Codex server echoing either granular or `"never"` on older CLIs via clean capability/fallback validation so existing CLI versions never break) while keeping `read-only` (`"never"` + `readOnly` sandbox) and `ask` (`"untrusted"` + `approvalsReviewer="user"`) airtight.
    - Pass explicit `collaborationMode` on every `turn/start` payload (`{"mode": "plan" if read_only else "default", "settings": {...}}` or simplified `collaborationMode` compatible with Codex app-server schema, with graceful fallback if an older server rejects unknown fields).
  - **Antigravity ACP (`acp.py`, `context_usage.py`)**:
    - Advertise `clientCapabilities.fs = {"readTextFile": True, "writeTextFile": False}` and implement JSON-RPC request handler `fs/read_text_file`: resolve path strictly inside `workdir.resolve()` via `os.path.realpath` / `is_relative_to` (rejecting symlinks outside `workdir`, `..` traversal, non-regular files, and files > 512 KiB), supporting optional `line` & `limit` parameters per ACP spec.
    - Upgrade `acp_prompt_usage` to read both `result.get("usage")` and `result.get("_meta", {}).get("antigravity", {}).get("geminiPromptUsage")` (handling camelCase/snake_case token fields and `contextWindow` if present, without ever hardcoding windows).

### 2. Deterministic Zero-LLM Cross-CLI Context Handoff & `memcanvas_thread_read` (Phase 2)

- **Fixing `A → B → A` External Session Amnesia (`external_session` v2)**:
  - Keep `agent_sessions.external_session_json` backward-compatible: each value at key `json.dumps([continuation_key, str(root), checkout])` can be either legacy `str` (auto-upgraded on read with `last_seen_rowid=None`) or structured dict:
    `{"thread_id": str, "last_seen_run_id": str, "last_seen_rowid": int, "retired_by_compaction": bool, "provider_instance_id": str}`.
  - In `launch.py`, inspect the latest completed/non-rewound run `rowid` in the session (`latest_rowid`). Native `resume_session_id` is ONLY eligible when:
    1. Entry exists and `not retired_by_compaction`;
    2. `entry["last_seen_rowid"] == latest_rowid` (no intervening runs on another CLI or non-shared instance!);
    3. User did not arm `/clear` (`reset_context=True`).
  - Otherwise, start a fresh native thread (`resume_session_id = None`) and invoke the deterministic handoff builder.
- **Deterministic Handoff Packer (`coding/context_handoff.py`)**:
  - `handoff_budget(context_window, image_count, file_count)`: caps text budget at `min(16_000 tokens / 64 KiB, window * 0.25 if window else 64 KiB)` minus `8_192` chars per image and `4_096` chars per file, floor `4_096` chars.
  - Collect all non-rewound runs since the last `context_clear` barrier (stored as `agent_sessions.context_cleared_after_rowid` or `config["context_cleared"]`) and build normalized timeline items (`user_message`, `assistant_reply`, `command_output`, `file_change`, `tool_call`).
  - Pack items strictly in T3's 7-level priority order:
    1. Latest user instruction
    2. Latest assistant reply
    3. First user instruction (post-clear anchor)
    4. Latest command / file operation outcome (tail-truncating command output to last `2_048` bytes so errors/tracebacks survive!)
    5. Latest `file_change` path list
    6. Remaining user/assistant turns newest-first
    7. Remaining tool items newest-first
  - Emit selected items in chronological order, plus an explicit `omitted_item_ids` index pointing to `memcanvas_thread_read(session_id, item_id, text_offset)`.
  - Escape leading `/` lines as `/\u2060` when target driver is `agy` so historical slash commands cannot trigger ACP slash-command parsing.
  - **Two-Phase Delivery**: record `handoff` metadata on the run (`status: "pending" -> "injected" | "inline"`, `from_agent`, `to_agent`, `included_count`, `omitted_count`, `omitted_item_ids`, `inline_context_length`). For Codex App Server, attempt `thread/inject_items` before `turn/start`; on JSON-RPC `-32601` (or non-Codex adapters), fall back deterministically to inline handoff block in the prompt packet.
  - **Unanswered Attachment Carryover & Overflow Auto-Handoff**: if the immediately preceding run failed/interrupted before completing and carried attachments, carry those verified attachment refs forward automatically (unless cleared); if a resumed native thread fails with a context-length/overflow error, mark `retired_by_compaction = True` on that external session entry and auto-retry once on a fresh native thread using the deterministic handoff packet.
- **`memcanvas_thread_read` MCP Tool (`packages/memcanvas-mcp/src/memcanvas_mcp/server.py`)**:
  - Add `memcanvas_thread_read(session_id, item_id, text_offset=0, max_chars=24000)` to BOTH `full` and `slim` `_SLIM_TOOL_NAMES` (update `plugin-templates/SKILL.md` and `tests/test_mcp_server.py` to match the 6 slim tools).
  - Clamp `max_chars` to `30_720` (30 KiB) and slice UTF-16 surrogate-safely (avoid splitting high/low surrogate pairs or combining grapheme edges). Return `{session_id, item_id, kind, text, text_offset, next_text_offset, total_chars}`.
- **Frontend Handoff & `/clear` UX**:
  - When user selects a foreign CLI (different `continuation_key`) on a session with history, DO NOT mutate/kill any live process; render a calm `<HandoffRow pending fromAgent=... toAgent=... />` banner above the composer. Upon Send, backend commits handoff metadata and timeline renders a subtle `TimelineSystemDivider` (`已将 N 轮上下文交接至 <Target>`).
  - Same-CLI model or reasoning-effort switches render a lightweight inline system note without handoff overhead.
  - `/clear` slash command arms a dismissible top banner ("下条消息将开启全新上下文") and passes `reset_context: true` on the next send.

### 3. Hidden-Ref Git Turn Checkpoints & Atomic File+Chat Rewind (Phase 3)

- **Hardened Git Helper & Hidden-Ref Checkpoint Service (`coding/checkpoints.py`)**:
  - Centralize hardened Git flags in `coding/checkout.py`: `-c safe.bareRepository=explicit -c gc.auto=0 -c maintenance.auto=false -c core.fsmonitor=false -c core.hooksPath=/dev/null` plus `GIT_CEILING_DIRECTORIES=<str(root.parent)>`, `GIT_OPTIONAL_LOCKS=0`, `GIT_TERMINAL_PROMPT=0`, `GIT_NO_LAZY_FETCH=1`.
  - Ref namespace: `refs/memcanvas/checkpoints/<scope>/ordinal/<n>` where `<scope>` is `checkout_id` (for worktrees) or `sess_<id>` (for direct repo runs, strictly sanitized `[A-Za-z0-9_-]+`).
  - Snapshot algorithm (zero mutation of user index or `HEAD`):
    1. Create a scratch temp file `GIT_INDEX_FILE` inside `tempfile.TemporaryDirectory()`.
    2. Seed scratch index from `HEAD` (`git read-tree HEAD` if `HEAD` exists) and run `git add -A` with `GIT_INDEX_FILE` pointing to the scratch file.
    3. `tree = git write-tree` -> `commit = git commit-tree <tree> [-p HEAD] -m "memcanvas checkpoint <run_id>"` -> `git update-ref <ref> <commit>`.
    4. Capture `pre_checkpoint_ref` right before run execution and `post_checkpoint_ref` right after diff collection; persist both in `agent_runs.config_json` (`checkpoint: {scope, ordinal, pre_ref, post_ref, base_head, checkout_id, worktree_isolated}`).
- **Atomic Worktree Cleanup (`worktree.py`)**:
  - When discarding a managed worktree, first atomically rename `<path>` to sibling `.removing-<checkout_id>-<hex>` (validating parent and non-symlink invariants), run `git worktree prune`, delete `refs/heads/<branch>`, and recursively delete the staged `.removing-*` directory (unlinking `.git` last or removing contents safely).
- **3-Invariant Atomic Rewind (`runtime/session_history.py` + `coding/checkpoints.py`)**:
  - Extend `RewindRequest` with `restore_files: bool = False` and `RewindResult` with `files_restored: bool`, `pre_rewind_ref: str | None`, `restored_attachments: list[dict]`.
  - Invariant 1 (Isolation Guard): When `restore_files=True`, require a valid `pre_ref` checkpoint commit in the bound repo AND verify no active run/lease/in-progress Git op AND verify checkout isolation (worktree-bound checkout matching the run's `checkout_id`, or explicit non-divergent direct checkpoint when the session explicitly owns direct edits with `allow_direct_restore` / clean validation — default UI enables file restore for any turn with a verified `pre_ref` in an isolated worktree and clearly labels/gates direct workspace restores).
  - Invariant 2 (Verify & Prepare Conversation Before Disk): Run all DB guards (`active_for_session`, `plan_item_attempts`, `plan_node_runs`, `checkout_leases`, `pre_ref` `cat-file -e` check) BEFORE touching disk.
  - Invariant 3 (Backup & Atomic Recovery): Before applying `pre_ref` tree to disk, write current workdir snapshot to `refs/memcanvas/pre-rewind/<uuid>` and copy `.git/index` to temp backup. Restore working tree via scratch `GIT_INDEX_FILE` + `git read-tree --reset -u <pre_ref>` / safe tracked+untracked sync (`git clean -fd` scoped strictly to files created after checkpoint or matched against checkpoint tree). If any step throws, immediately restore from `pre-rewind` ref + backed-up `.git/index` and roll back the SQLite transaction.
- **UI Confirmation Modal (`Message.tsx` + `RewindDialog.tsx`)**:
  - Clicking `Rewind` opens a clean Base UI AlertDialog/Dialog showing affected turn count, restored prompt preview, and explicit choice between 「同时还原文件改动」 (enabled when target run has a valid checkpoint) and 「仅回退对话保留文件」. Confirming restores original prompt text AND attachments to the composer.

### 4. 60fps Streaming Isolation, Block-Split Markdown & Calm Work Logs (Phase 4)

- **Dedicated Per-Run Streaming Store (`stores/useStreamingTextStore.ts`)**:
  - Move hot token-by-token `streamingText` and `streamingReasoning` writes out of `useAgentThreadsStore.runsById` into `useStreamingTextStore` (`textByRun`, `reasoningByRun`, `phaseByRun`).
  - Each streaming bubble subscribes solely to `useStreamingTextStore(s => s.textByRun[runId])`. Completed runs read persisted `record.final_answer` directly.
  - `reduceRun` only updates `useAgentThreadsStore` for structural events (tool calls, approvals, status transitions, terminal completion), eliminating O(N) timeline re-renders per token!
  - Evaluate `babel-plugin-react-compiler` cleanly with Vite 6 + React 19 + Vitest; adopt if 100% test/build green, otherwise keep targeted memoization + store isolation cleanly without introducing build flakiness.
- **Block-Split Persistent Markdown + Lazy Incremental Shiki (`features/inspector/MarkdownView.tsx`, `markdownBlocks.ts`, `codeHighlight.ts`)**:
  - `splitMarkdownStreamBlocks(markdown)` splits top-level Markdown blocks cleanly (preserving fenced code blocks, tables, lists, blockquotes) into stable keyed blocks and **keeps blocks split after streaming completes**, preventing DOM remounts that wipe text selection or wrap toggles.
  - CSS `@starting-style` 600ms one-shot fade-in on newly mounted stream blocks inside `chat-tokens.css` (respecting `prefers-reduced-motion`).
  - Syntax highlighting: install `shiki` and wrap `shiki/core` + `createJavaScriptRegexEngine()` + lazy dynamic language loaders in a dynamically imported chunk (`import("./shikiHighlighter")`), with per-line memoization so streaming code blocks only highlight newly appended lines and NEVER bloat the initial HTML entry chunk (`check-chat-bundle.mjs` stays 100% green, zero CDN fetches!).
  - Add per-block **Wrap** toggle button, double-click inline `<code>` full-span selection (`window.getSelection().selectAllChildren`), and lazy Mermaid diagram block support (or clean fallback toggle) without bloating initial bundle.
- **Zero-Render Timers, Visibility-Paused Animations & Calm Work Logs**:
  - Replace `setInterval` React state elapsed timers with a shared `tickTextContent(el, startedAtMs)` rAF/1s DOM textContent mutator (0 React renders).
  - Attach `IntersectionObserver` to pulsing live indicators to pause animations when scrolled offscreen (`data-offscreen="true"`).
  - Surface real protocol startup phases (`connecting`, `initializing`, `resuming_thread`, `starting_turn`, `waiting_first_token`) emitted from backend adapters/runner.
  - Auto-fold completed turn work logs (reasoning + tool runs) into a calm single-line summary `已用时 Xs >` (expandable on click, persisting user toggle).
  - Mount a single top-level `<Tooltip.Provider>` (`SharedTooltipProvider`) around the workbench instead of per-button providers.

### 5. Reading Ergonomics, Fisheye Minimap, `Cmd+F` Highlights Search & Zero-Interruption Composer (Phase 5)

- **Turn Top-Anchoring & Hysteresis Scroll (`TimelineViewport.tsx`)**:
  - On user Send (`anchorTurnId`), compute dynamic `anchoredEndSpace` CSS padding/spacer so the newly sent user bubble scrolls cleanly to the top of the viewport with room below for streaming output; smoothly collapse/release when content fills or user scrolls away.
  - Upgrade scroll follow to `40px` hysteresis (`dist <= 40` re-attaches, `dist > 40` detaches) and `150ms` debounced `JumpToLatestButton` visibility.
- **Zero-Render Split-DOM Fisheye Minimap (`MessageRail.tsx`)**:
  - Track visible `[data-message]` nodes via `IntersectionObserver` writing `el.dataset.inView` directly on minimap tick buttons (zero React state churn during scroll!), with `pointer-events` scoped only to the interactive hit-track so text selection in the transcript is never intercepted, plus smooth CSS fisheye hover scaling and tooltip preview.
- **Native `CSS.highlights` In-Thread Search (`ThreadFindBar.tsx`, `useThreadFind.ts`)**:
  - Intercept `Cmd/Ctrl+F` when focus is inside the chat pane (leaving browser find alone elsewhere); walk visible/viewport-prioritized text nodes inside the transcript, register `Highlight` ranges on `CSS.highlights.set("thread-find", ...)` and `CSS.highlights.set("thread-find-current", ...)` styled via `::highlight(...)` in `chat-tokens.css` (using semantic CSS vars, 0 raw hex!).
  - Support `beforematch` / programmatic expansion of collapsed `<details>` (`ReasoningRow`, folded work logs, long user bubbles) when stepping to a match inside them. Graceful fallback if `CSS.highlights` is absent in jsdom/older WebViews.
- **Long User Bubble Auto-Fold & Media-First Polish (`Message.tsx`, `chat-tokens.css`)**:
  - Measure user bubble height; if `≥ 22rem`, clamp visually to `11rem` with `mask-image: linear-gradient(...)` fade and an inline expand/collapse pill. Render user attachments media-first with subtle `1px` inset hairline.
- **Zero-Interruption Composer & Queued Bubbles**:
  - **1500ms Typing Guard**: track `lastTypedAt` in `PromptEditor`; incoming approval/question cards wait up to `1500ms` after the last keystroke before taking focus/expanding (showing a non-intrusive pending badge in the meantime).
  - **Typing-to-Decline Approvals**: typing inside the approval dock smoothly switches to decline-with-feedback mode; pressing Submit sends `approved: false, reason`.
  - **500ms Stop Guard**: ignore Stop clicks within `500ms` of the Send button transitioning to Stop.
  - **Question Shortcuts & Displaced Answer Recovery**: `1–9` (or `Opt+1–9` when editing) selects option; single-select advances to next question after `200ms`; if a custom text answer is displaced by option selection or dismiss, stash it into main draft with a one-click Undo toast/chip.
  - **Inline Dashed Queued Bubbles**: render queued turns as subtle dashed bubbles at the bottom of the transcript; clicking Edit loads text + attachments directly into the main TipTap `PromptEditor` (with an editing-queue banner & Save/Cancel).
  - **Global Type-to-Focus + Cached `EditorState` + 15s Idle Caret + Prompt Stash + Secret Guard**:
    - Window `keydown` listener focuses `PromptEditor` on printable keys when no other input/dialog has focus.
    - Cache ProseMirror `EditorState` per `sessionId` in a bounded LRU map (max 16 sessions) so switching tabs preserves undo stack and cursor instantly.
    - CSS idle caret hint after 15s inactivity; Prompt Stash button/shortcut to park & pop a draft; local regex detector on paste for common API key prefixes (`sk-`, `sk-ant-`, `ghp_`, `AIza`, `AKIA`, `xoxb-`) showing an inline dismissible warning banner without logging the secret.

## Risks / Trade-offs

- **[Risk] Codex `collaborationMode` or granular `approvalPolicy` rejection on older Codex CLI versions** → Mitigation: probe/detect `-32600`/`-32602` invalid-param errors during handshake and gracefully fall back to the verified compatible policy without breaking existing Codex installs, covered by offline mock server tests.
- **[Risk] Shiki highlighter increasing frontend bundle size or breaking `check-chat-bundle.mjs`** → Mitigation: use `shiki/core` + `shiki/engine/javascript` loaded strictly behind dynamic `import()` with lazy per-language grammars, verified against `scripts/ratchets/run_all.py --require-dist`.
- **[Risk] React Compiler compatibility with Vite 6 / TipTap / Vitest** → Mitigation: benchmark and run full Vitest + Vite build + Playwright; adopt only if zero regressions, keeping per-run streaming store isolation as the primary 60fps guarantee.
- **[Risk] Git checkpointing slowing down turns on large repositories** → Mitigation: run checkpoint creation on worker thread under repository lock, keep `core.fsmonitor=false` / `gc.auto=0`, and enforce a strict timeout so a slow checkpoint never deadlocks a turn (degrading gracefully with warning metadata rather than losing the agent response).
- **[Risk] File rewind risking unintended data loss in non-isolated direct repositories** → Mitigation: enforce 3 safety invariants (always write `pre-rewind` hidden ref + `.git/index` backup before touching disk; validate active runs/leases/Git ops; keep default `restore_files=False`; gate UI clearly by checkpoint availability and isolation scope).

## Migration Plan

- Additive SQLite column migrations (`agent_sessions.provider_instance_id`, `agent_sessions.context_cleared_after_rowid`) run idempotently via `AGENT_COLUMN_MIGRATIONS` on workspace open; all existing rows default cleanly (`NULL` -> driver ID / no clear barrier).
- Legacy string entries in `agent_sessions.external_session_json` are transparently read as `{thread_id: val, last_seen_rowid: None, retired_by_compaction: False}` and upgraded on next write.
- All 6 architecture ratchets (`--prune --require-dist`), OpenAPI sync, 3 pytest groups (product / research / clean venv), Vitest, and dual-theme Playwright E2E must pass before isolated macOS packaging in `apps/desktop/src-tauri/target/t3-experience-v066`.
