## Context

See `proposal.md` and the code-level Orca comparison in the session research report. MemCanvas v0.63 (`44f9ce7`) established a solid, tested backend model catalog service (`coding/catalog/`), SQLite cache, and WebSocket `catalog.updated` sync into `useCatalogStore.ts`, while keeping all 6 architecture ratchets green (`max-lines` ≤ 350 TS/Py, ≤ 400 TSX, ≤ 800 tests; 0 new `.css` files; 0 raw `#hex`; 0 `CustomEvent`; 0 hot Map whole-table subscriptions; OpenAPI zero drift; 4 lazy heavy chunks).

This change rebuilds the entire chat dialog surface — both the bottom composer ecosystem and the transcript/dock/turn loop above it — to reach Orca's daily-driver usability, visual cohesion, and interaction depth.

## Goals / Non-Goals

**Goals:**
- Eliminate every structural UX flaw observed in real use: popovers covering editor text, raw `<textarea>` inserting ugly `@path` strings and losing drafts, lost cross-agent search and 2-step model+effort friction, stray wide-screen `...` buttons, raw `> ` reply injection, single-line queue editing, cramped approvals, and plain-text tool/reasoning dumps.
- Reuse MemCanvas's existing `@base-ui/react` (`1.10.0`) Portal Popover/Tooltip primitives, v0.63 `useCatalogStore`, Tailwind v4 tokens, and all 6 architecture ratchets without introducing new CSS files or raw hex colors.
- Add minimal, safe backend endpoints for in-place Git branches/checkout, read-only local/project Skills discovery, queue reordering, approval decline notes, and non-destructive session Fork / Rewind.

**Non-Goals:**
- Native macOS audio / OS dictation capture (out of scope for v0.64; avoids Tauri native microphone permission changes).
- Modifying SQLite table schemas destructively or altering `src-tauri/` native Rust code.
- Adding heavy WYSIWYG rich-text serialization (Tiptap operates strictly on a plain-text schema so outgoing CLI prompts remain verbatim plain text).
- Automated remote git fetch/push or forced checkout with dirty worktrees.

## Decisions

### 1. Portal Popovers + Base UI Tooltip + Tucked Tray + Dock Space Governor
- Extend [Popover.tsx](file:///Users/linkwind/Code/MemCanvas/apps/desktop/src/components/ui/Popover.tsx) (supporting `collisionPadding`, `anchor`, `initialFocus`, `finalFocus` focus-return hooks) and add a thin Base UI `Tooltip.tsx` primitive in `components/ui/`.
- Migrate **every** composer popup (Unified Model/Effort Switcher, Permission Picker, Branch Picker, Context Usage, Autocomplete `/` & `@`, Selection-to-Chat) onto Base UI `Popover.Portal`, anchored to the trigger or outer composer card (`side="top"`, `collisionPadding={8}`) so menus NEVER cover the input lines.
- Align transcript and composer to one shared `--chat-content-max-width` (`46rem` default, responsive) CSS variable in `chat-tokens.css` / `composer.css` (0 new CSS files).
- Implement Orca's **Tucked Tray Stack** in `composer.css`: when `ComposerTrayStack` has visible rows directly above `ComposerCard`, inset it `8px` per side, remove bottom border/radius, and tuck `margin-bottom: -8px` cleanly behind the composer's opaque rounded top border (`z-index: 1`).
- Implement `ChatDock` (`NativeChatDock` pattern): wrap transcript with `min-h-[clamp(5rem,40%,16rem)] flex-1` and dock with `min-h-0 shrink flex flex-col`; replace JS `textarea.style.height = "auto"` with pure CSS `max-h` using `lh` and container-query `cqh` units so composer height never jumps or crushes the transcript.

### 2. Unified Cross-Agent Model + Thinking Depth Portal Switcher & Quiet Toolbar
- **Toolbar (`ComposerToolbar.tsx`)**:
  - Left: `+` attach/reference trigger, **icon-only Permission button** (Base UI Tooltip shows active policy + agent note; warning semantic token for `auto`), and active-only mode chips (`Plan ×`, `Goal ×`).
  - Right: single compact Model + Effort trigger (`[AgentIcon] GPT-6.3-Astra · 中 ⌄`, collapsing to icon on narrow width), conditional Context Usage Ring, and circular Send/Stop/Steer button wrapped in Base UI Tooltip (showing `⌘↵ 实时插话` / disabled reason).
  - Measure real DOM widths with `ResizeObserver` (Orca pattern) and mount `...` **only when controls actually overflow**.
- **Unified Switcher Popover (`ModelEffortSwitcher.tsx`)**:
  - Top full-width cross-agent search input (`↑`/`↓`/`Enter` navigates across all available agents' models, highlighting matching agents in left rail).
  - Left 38px Agent Icon Rail (browses without persisting until pick).
  - Center model list (zero `精选`/`默认` clutter, `跟随 CLI 默认`, Claude alias preservation + muted `detail`, folded `更多模型 (N)`, honest skeleton/signed-out/retry, 1-step custom ID for active agent).
  - Integrated Codex/Antigravity Thinking Depth panel: renders as a **right column** on wide popovers (`≥ 520px`, 4-bar `<EffortBars />` + localized names + 1-line descriptions + `跟随 CLI` + `✓`) and folds into a compact bottom effort row/sub-panel on narrow panes (`< 520px`). Preserves R2 (changing effort never freezes implicit default model) and never auto-upgrades cost tiers when switching models.
  - Quiet footer row: `会话运行设置…` (opens inline sub-view for transport/location/reset without needing a stray wide-screen `...`!) and `管理本机 Agent…`.

### 3. Tiptap Plain-Text Rich Editor + Inline Atomic Pills + Persistent Drafts
- Add `@tiptap/react`, `@tiptap/pm`, `@tiptap/starter-kit` (with rich formatting nodes disabled: paragraph + hardBreak only), and `@tiptap/extension-placeholder` to `apps/desktop/package.json`. Keep ProseMirror/Tiptap inside `BotHome` chunk or a dedicated lazy/shared vendor chunk (`vite.config.ts`) so the 4 lazy heavy chunks (`TaskPlanWorkbench`, `RepoPage`, `vendor-flow`, `vendor-elk`) remain 100% isolated and HTML entry closure stays lean.
- Custom atomic inline NodeViews:
  - `fileRef` (`@path` — file-type icon, click opens file preview, Backspace deletes atomically);
  - `memoryRef` (node kind icon + title, click focuses canvas node, serializes cleanly without leaking `@HEAD:id` into editor);
  - `imageRef` (`#1`, `#2` — synced with numbered image strip);
  - `skillRef` (`$skill` — Package icon + readable name);
  - `pastedText` (`Pasted text · N 行` — click opens preview lightbox, clipboard copy restores original text!).
- Live Markdown ProseMirror Decoration plugin (`composerMarkdown.ts`): styles fenced code blocks (with language pill), inline code, headings, emphasis, and clickable `- [ ]` / `- [x]` task checkboxes purely as visual decorations over untouched plain text, pausing redraws during IME composition.
- Persistent Drafts (`draftPersistence.ts`): debounced save of `{ text, docJson?, attachments?, memoryRefs?, replyTarget?, caret? }` per `(workspaceId, sessionId)` in `localStorage` with quota-exceeded fallback + quiet `DraftNotSaved` icon; strict `imeGuard` ensuring `Enter` and async draft clears never corrupt active CJK IME composition.

### 4. Backend Safe Endpoints (Git Branches, Skills, Queue Reorder, Decline Reason, Fork & Rewind)
All endpoints obey existing auth, canvas role (`read` vs `write`), path traversal safety, and OpenAPI sync:
1. **Git Branches & Checkout** (`routers/git.py` + `memcanvas.engine.repo_git`, matching existing `/api/repo/git/*` routes):
   - `GET /api/repo/git/branches` (optional `canvas_id` checked for `read` role): lists local branches (`git for-each-ref --format=%(refname:short)%00%(HEAD) refs/heads`), current branch / detached HEAD SHA, and `dirty` flag (read-only, no network).
   - `POST /api/repo/git/checkout` (`{ branch: str, canvas_id?: str }`): runs under `workspace_change_lock`, enforces `write` role when `canvas_id` is supplied (and workspace writability), rejects if any active direct-checkout run holds the repository (non-blocking check against active runs / `lock_repository`), requires `branch` to match an existing local `refs/heads` entry verbatim (zero `-` flag injection or detached SHA accidents), executes `git switch -- <branch>` without `--force` (mapping dirty conflicts to 409 with readable error), and publishes `workspace.repo_updated` over `state.hub`.
2. **Read-Only Skills Discovery** (`coding/skills.py` + `routers/system.py` / `routers/sessions.py`):
   - `GET /api/canvases/{canvas_id}/skills` (plus `GET /api/projects/{project_id}/skills` alias): scans bounded directories (`≤ 100` skills, `≤ 64 KiB` per `SKILL.md`, `os.path.realpath` containment refusing symlink escapes, never executing scripts): project `.codex/skills`, `.claude/skills`, `.agents/skills` (`scope="project"`) and user `~/.codex/skills`, `~/.claude/skills`, `~/.gemini/config/skills` (`scope="user"`, overridable via `MEMCANVAS_USER_SKILLS_DIRS` in tests!). Parses YAML frontmatter `name` & `description` safely without `yaml.load` code execution.
3. **Queue Reorder** (`routers/queue.py` + `runtime/turn_queue.py`):
   - `POST /api/agent/sessions/{session_id}/queue/reorder` accepting `{ item_ids: list[str] }` under `workspace_change_lock` (`write` role): rejects with 409 if `sid in self._sending` (live steer in flight) or if `item_ids` is not an exact duplicate-free permutation of currently queued IDs (concurrent queue drift), preserves `paused` state consistently, updates `updated_at`, and publishes `session.queue.updated`.
4. **Approval Decline Reason & Question Attachments** (`routers/sessions.py`, `coding/interactions.py`, `coding/dialects/{claude_session,codex_interactions,acp}.py`):
   - Reuse existing `ApproveToolRequest.reason` (tightened to `max_length=2000`) & `HITLDecision.reason` instead of adding a duplicate field. Upgrade `Interactions` with `approval_decision(...) -> HITLDecision` (preserving bool `approval(...)` compatibility) and always emit `reason` in `tool.interaction_resolved`.
   - Maintain strict wire-protocol honesty per driver: **Claude** (`claude_session.py`) advertises `decline_feedback: true` in approval metadata and forwards `{"behavior": "deny", "message": f"The user denied this action and said:\n{reason}"}` natively; **Codex App Server** (`codex_interactions.py`) and **ACP** (`acp.py`) advertise `decline_feedback: false` and keep their strict wire payloads (`{"decision": "decline"}` / `{"outcome": outcome}` — never sending unsupported JSON-RPC fields), persisting any user note on the resolved event while keeping UI copy honest.
   - Extend `AnswerQuestionRequest` with optional `attachments: list[ComposerAttachmentRef] = []`, validated via `resolve_attachments(ws_dir, req.attachments)` and appended cleanly to the formatted answer text passed to interactive drivers.
5. **Session Fork, Rewind, Explicit History Hydration & Reasoning Persistence** (`routers/sessions.py`, `runtime/launch.py`, `coding/packet.py`, `coding/output.py`, `bot_home.py`, `memcanvas.storage.run_repo`):
   - **No destructive SQLite schema changes**:
     - `AgentSessionRecord` stores `external_session: dict[str, str]` (keyed by `json.dumps([adapter.id, str(root), checkout])`). Both Fork and Rewind MUST clear `external_session={}` on the target session so the CLI starts a fresh external thread instead of resuming/mutating a diverged remote thread.
     - **Explicit History Hydration (`launch.py` + `packet.py`)**: Because `launch.py` does not auto-inject prior turns when `resume_session_id is None`, add bounded `conversation_history: str = ""` to `build_coding_task_packet(...)` hydrated from prior non-rewound terminal runs (and `compacted_summary`) whenever a session launches without a native `resume_session_id` (covering Fork, Rewind, and cross-CLI switches!).
     - `POST /api/agent/sessions/{session_id}/fork` (`{ run_id?: str }`): creates a new independent session on the same canvas inheriting `(executor, model, reasoning_effort, bound_node_ids)` with `external_session={}`, clones non-rewound runs up to `run_id` (stripping `checkout_id`, `proposal_id`, `idempotency_key`, `follow_up_of_attempt_id`), links the new session to the source bot's `workbench_tasks` when forked from a bot session, and publishes `session.updated` / `bot.updated`.
     - `POST /api/agent/sessions/{session_id}/rewind` (`{ run_id: str }`): runs under `workspace_change_lock`; refuses (409) if the session has an active run, or if any affected run belongs to `plan_item_attempts`, `plan_node_runs`, or holds an active `checkout_lease`; marks `run_id` and subsequent runs in that session as `status="rewound"` (preserving audit rows), clears `external_session={}` and `compacted_summary`, pauses any queued turns in that session, and returns `{ prompt }` so the frontend restores the rewound prompt right into the composer. Update `run_repo.list_runs(...)`, `bot_home.py` (`workbench_timeline JOIN agent_runs`), and `timelineRows.ts` to filter out `status='rewound'` consistently.
     - **Reasoning & Full Reply Persistence (`coding/output.py`, `session_runtime.py`, `bot_home.py`)**: Accumulate bounded `reasoning_text` (≤ 32 KiB) and `reasoning_duration_ms` in `_Output` (`coding_summary`) and `output_snapshot()` so `ReasoningRow` survives page reload & SSE reconnect; lift `bot_home.py`'s 1,200-char `summary` truncation (up to 64 KiB) and surface `reasoning_text` / `reasoning_duration_ms` / `tool_calls` so Bot Home and independent sessions share the exact same rich transcript components.

### 5. Orca-Grade Transcript: Bubbles, ReasoningRow, Natural-Language ToolRunRow & Optimistic Recovery
- **Optimistic Delivery**: `useAgentThreadsStore` records an optimistic pending user bubble immediately on submit; on failure or `signed_out`, attaches an inline delivery error notice with `重试` / `编辑` / `去登录` right under the user's bubble instead of only firing a transient toast and losing context.
- **Independent `ReasoningRow.tsx`**: extracts streaming & persisted reasoning blocks (`run.reasoningText` / trace reasoning spans) into a dedicated collapsible row with Brain icon (`思考中…` / `已思考 4s`), smooth height transition, and persisted disclosure state.
- **Natural-Language `ToolRunRow.tsx`**: translates raw tool names & args (`Bash`/`command_execution`, `Read`/`file_read`, `Edit`/`Write`/`file_change`, `Grep`/`Glob`, `mcp__*`) into crisp localized human sentences (`读取了 3 个文件 · 运行了 pytest ✓`), renders viewed images inline when present, and expands into structured rows (tool icon, clickable relative path or command line, collapsible output) instead of `\n`-joined raw strings.
- **Selection-to-Chat & `ReplyStrip`**: `SelectionAddToChatPopover` listens to settled text selections inside the transcript and floats a Base UI Portal `[Quote] 加入对话` button; choosing Reply or Add to chat sets a structured `replyTarget` rendered at the top of `ComposerCard` (click jumps to & briefly rings the original message; serializes cleanly as quote context on send without mutating editor text).

## Risks / Trade-offs

- **[Risk] Adding Tiptap/ProseMirror increases bundle size** → Mitigation: install minimal `@tiptap/core` + `@tiptap/pm` + `@tiptap/react` + `@tiptap/extension-document/paragraph/text/history/hard-break/placeholder` (or tree-shaken `@tiptap/starter-kit`), keep it inside the `BotHome` / editor manual chunk so HTML entry stays lean and all 4 lazy chunks stay isolated, and verify via `check-chat-bundle.mjs`.
- **[Risk] Tiptap `contenteditable` breaks existing E2E/Vitest `textarea` selectors** → Mitigation: expose `role="textbox"`, `aria-multiline="true"`, `aria-label="任务描述"` on the ProseMirror root (`NativeChatPromptEditor` pattern) so accessible Playwright/Testing Library locators (`getByRole("textbox", { name: "任务描述" })`) work seamlessly, and update only raw `textarea` DOM queries cleanly.
- **[Risk] Session Rewind / Fork mutating an active Codex/Claude native thread** → Mitigation: always clear `external_session_id` on forked sessions and rewound sessions so the next turn launches a fresh CLI thread hydrated with exact prior conversation summary rather than silently diverging from remote CLI state.
- **[Risk] Skills directory scanning reading arbitrary files or symlink escapes** → Mitigation: strict allowlist of skill directories, `os.path.realpath` containment checks, max 100 entries, max 64 KiB per `SKILL.md`, safe frontmatter parsing only, and test env override (`MEMCANVAS_USER_SKILLS_DIRS`).
- **[Risk] File size ratchets (`max-lines` ≤ 350/400)** → Mitigation: decompose every new feature into focused cohesive modules (`PromptEditor`, `editorPills`, `composerMarkdown`, `ModelEffortSwitcher`, `EffortPanel`, `ReplyStrip`, `SelectionAddToChatPopover`, `ReasoningRow`, `ToolRunRow`, `BranchPicker`) from day one.

## Migration Plan

Execute in 5 incremental, independently reviewed & visually verified phases on top of `v0.63` (`44f9ce7`):
1. **Phase 1**: Base UI Portal `Popover`/`Tooltip`, Dock Space Governor, Tucked Tray Stack, Quiet Toolbar, Unified Cross-Agent Model + Codex/Antigravity Thinking Depth Switcher, and In-Place Git Branch Picker (backend + UI).
2. **Phase 2**: Tiptap Plain-Text Rich Editor, Inline Atomic Pills, Live Markdown Decorations, Persistent Drafts + IME Guard, Read-Only Skills Discovery API, `/` Commands+Skills Menu, and Fuzzy `@` Mention Menu with Bot Session Drill-Down.
3. **Phase 3**: Selection-to-Chat Popover, `Replying to ...` Strip (with jump-to-original), Whole-Pane Drop + `#1/#2` Numbered Attachments + Lightbox Annotator, Queue Drag-Reorder (backend + UI) & In-Place Multiline Rich Edit, and Approval Decline-with-Note + Question Attachments.
4. **Phase 4**: Orca-Grade Transcript — User Bubble vs. Document Prose, Optimistic Delivery & Failure Recovery, Independent `ReasoningRow`, Natural-Language `ToolRunRow`, Paced Markdown + Clickable Repo Paths, Upgraded `InlineTurnDiff`, and Backend + UI Session Fork & Rewind.
5. **Phase 5**: Comprehensive Dual-Theme Visual Audit (`1440×900`, `1024×680`, `320×680`), Full Regression Suites, 6/6 Architecture Ratchets, Strict OpenSpec Validation, and Isolated macOS `.app`/`.dmg` Build & Verification.
