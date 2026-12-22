## Why

Although MemCanvas v0.63 solved real CLI model discovery and caching, the chat dialog itself still feels far from a daily-driver desktop coding client like Orca: composer popovers cover the textarea while typing, the raw `<textarea>` inserts ugly `@path` strings and loses drafts on reload, model switching lost cross-agent search and forces opening two popovers for model + effort, `/` and `@` menus lack Skills discovery and fuzzy path matching, quoting dumps raw `> ` markdown into the draft, queued edits are single-line `<input>` boxes detached from the composer, and the transcript renders tool runs and reasoning as plain text lines without optimistic delivery recovery, Rewind, or Fork.

## What Changes

Overhaul MemCanvas's entire AI chat dialog across all 6 Orca pillars while reusing our v0.63 catalog service and respecting all 6 architecture ratchets:

1. **Visual Geometry, Portal Popovers, Tucked Tray Stack & Dock Governor**:
   - Move all composer popovers (Model/Effort Switcher, Permission, Branch Picker, Context Usage, Session Runtime Settings, Autocomplete) onto Base UI Portal `Popover`/`Tooltip` (`side="top"`, `collisionPadding={8}`) anchored cleanly to the composer/trigger edge so menus NEVER cover the input text.
   - Align transcript and composer to one shared `--chat-content-max-width` vertical lane, tuck the queue/task tray cleanly behind the composer's rounded top corners (`margin-bottom: -0.5rem`), and add a Dock Space Governor preserving ≥ 40% transcript height with pure CSS `lh`/`cqh` elastic composer sizing.
2. **Orca-Minimal Toolbar + Unified Cross-Agent Model/Effort Switcher + In-Place Branch Picker**:
   - Streamline toolbar: left side has `+`, icon-only Permission button (with Base UI Tooltip), and active-only mode chips (`Plan ×`, `Goal ×`), with ZERO stray `...` button on wide screens (`ResizeObserver` collapses controls into `...` only on genuine overflow); right side has one compact `[Icon] Model · Effort ⌄` trigger, conditional context usage ring, and circular Send/Stop/Steer button with shortcut/disabled-reason Tooltip.
   - Rebuild Model/Effort Switcher as a unified Portal popover with **full-width top cross-agent search**, left Agent Rail, center clean model list (deduplicated Claude aliases, folded `更多模型 (N)`, honest loading/signed-out/retry, 1-step custom ID), and **integrated Codex/Antigravity Thinking Depth panel** (right column with 4-bar intensity icons + friendly labels + 1-line descriptions + `跟随 CLI` on wide panes, compact bottom bar/sub-view on narrow panes) plus quiet footer links for Session Runtime Settings & Manage Local Agents.
   - Add read-only/safe Git branch listing & checkout endpoints (`GET /api/canvases/{canvas_id}/repo/branches`, `POST /api/canvases/{canvas_id}/repo/checkout`) powering an in-place 22px workspace footer with path copy + real Branch Picker.
3. **Tiptap Plain-Text Rich Editor, Inline Atomic Pills, Live Markdown & Persistent Drafts + Skills / Fuzzy `@`**:
   - Adopt `@tiptap/react` + `@tiptap/pm` + `@tiptap/starter-kit` + `@tiptap/extension-placeholder` using Orca's plain-text schema (exact outgoing CLI text stays pure text) with inline atomic NodeView pills (`@file`, memory node, `#1` image ref, `$skill`, `Pasted text`), live Markdown/code-block decorations (including clickable `- [ ]` checkboxes and code-fence language label), per-session persistent drafts (`localStorage`/IndexedDB with quota fallback & caret restoration), and strict IME composition protection.
   - Add `GET /api/canvases/{canvas_id}/skills` (safe read-only project/user `SKILL.md` discovery) and upgrade `/` menu (`Commands` with monospace arg hints & descriptions + `Skills` with scope badges & retry) and `@` menu (`Memory` / `Bots -> Sessions` drill-down via `→` / `Files` with file icons, fuzzy subsequence match + highlight, filename/dir split).
4. **Selection-to-Chat, True `Replying to ...` Strip, Numbered Images + Whole-Pane Drop, Queue Reorder/Rich Edit & Decline-with-Note Approvals**:
   - Add floating Portal `[Quote] 加入对话` on transcript text selection (`SelectionAddToChatPopover`) and top-of-composer `Replying to ...` strip (`ReplyStrip`) with click-to-reveal original message and `×` cancel (removing raw `> xxx` draft injection).
   - Add whole-chat-pane drag-and-drop overlay, `#1/#2` numbered image thumbnails with upload progress & retry, and click-to-annotate box/number markup inside image preview lightbox.
   - Add `POST /api/agent/sessions/{session_id}/queue/reorder` and upgrade queued cards to tucked seamless rows with drag-reorder, hover-mask reveal tools, in-place multiline editor (preserving attachments), and `⌘/Ctrl` steer highlight.
   - Add optional `decline_note` (`declineWords`) on approval denial so users can steer the agent when refusing a tool call, plus question card attachment support.
5. **Orca-Grade Message Stream: User Bubble, Reasoning Disclosure, Natural-Language Tool Runs, Optimistic Delivery, Rewind & Fork**:
   - Differentiate right-aligned user bubbles (`max-w-[80%]`, hover Copy/Reply/Rewind/Time) from full-width clean assistant prose (hover Copy/Reply/Fork/Scroll-to-top/Time), with optimistic sending bubbles and inline `Retry / Edit / 去登录` failure recovery.
   - Add independent collapsible `ReasoningRow` (`🧠 已思考 4s` / `思考中…`) and natural-language `ToolRunRow` (`读取了 3 个文件 · 执行了 pytest ✓`, structured expandable rows, inline viewed images), smooth paced Markdown with clickable repo file links, and upgraded `InlineTurnDiff` with file icons & syntax-highlighted patches.
   - Add backend `POST /api/agent/sessions/{session_id}/fork` and `POST /api/agent/sessions/{session_id}/rewind` (preserving data integrity without destructive SQLite schema migrations).

## Capabilities

### New Capabilities

_(None — all behaviors strengthen existing chat composer, turn stream, and runtime contracts.)_

### Modified Capabilities

- `orca-composer-and-turn-queue`: Upgrade to Portal popovers, Tiptap plain-text rich editor with inline atomic pills & persistent drafts, `/` Skills & fuzzy `@` with Bot session drill-down, tucked queue drag-reorder & inline multiline editing, and `Replying to ...` / selection-to-chat quoting.
- `t3-composer-attachments-and-controls`: Upgrade toolbar minimalism (icon-only permissions, zero wide-screen `...`), last-used `(agent, model, effort)` persistence without `CLI 默认`, unified cross-agent Model + draggable capsule EffortSlider Portal switcher, real provider-reported context usage ring, in-place Git branch picker, whole-pane drop, `#1/#2` numbered attachments, and image lightbox annotation.
- `conversational-turn-stream-and-dock`: Upgrade Dock space governor, optimistic delivery & failure recovery, user bubble vs. document prose, independent collapsible `ReasoningRow`, natural-language `ToolRunRow`, decline-with-note approvals, clickable repo file paths, session Rewind / Fork, and automatic turn-end project memory with passive `MemoryUpdatedRow`, Re-Add Guard, and list-first `ProjectMemoryListView`.
- `multi-cli-runtime-and-catalog`: First-class Antigravity (`agy`) ACP adaptation (account email/plan, real variant effort deduction, cold-probe budget), Claude alias deduplication, last-used model/effort preference persistence, and real provider-reported `coding.context_usage` across Codex, Claude, and ACP transports with zero hardcoded window fallback.

## Impact

- **Dependencies**: Add `@tiptap/react`, `@tiptap/pm`, `@tiptap/starter-kit`, `@tiptap/extension-placeholder` to `apps/desktop/package.json` (zero extra heavy graph/layout deps; verify bundle budgets).
- **Backend**: New safe endpoints for repo branches/checkout, read-only skills discovery, queue reorder, approval decline note, session fork & rewind; OpenAPI + `schema.generated.ts` synced.
- **Frontend**: `components/ui/{Popover,Tooltip}.tsx`, `features/chat/composer/*` (Tiptap editor, Portal switcher, Dock, ReplyStrip, SelectionAddToChatPopover, BranchPicker), `features/chat/{ReasoningRow,ToolRunRow,InlineTurnDiff,Message,ComposerTrayStack,DockedPromptCard}*`, `features/bots/{Timeline,ChatHost}*`, `features/agents/{ThreadComposer,AgentsStage}*`.
- **Verification**: Full backend + frontend + E2E suites, 6/6 architecture ratchets (0 new `.css` files, 0 raw `#hex`, 0 `CustomEvent`, line caps, 4 lazy chunks), dual-theme screenshots across 3 viewports, and isolated macOS `.app`/`.dmg` build.
