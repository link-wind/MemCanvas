## Purpose

Align MemCanvas's bottom chat composer with T3 Code's quiet, keyboard-driven, multimodal input workflow: removing visual jitter and duplicated chrome, splitting model and reasoning effort into lightweight pills with unified cross-CLI search, exposing an always-scannable Git branch and worktree environment strip, supporting prompt history and shortcuts, collapsing large pastes and memory references into clean atomic pills, and passing uploaded screenshots and files end-to-end across Codex, Claude, and Gemini CLIs.

## Requirements

### Requirement: Multimodal Composer Attachments and Multi-CLI Passthrough
The server SHALL provide workspace-scoped endpoints to upload, preview, and delete composer attachments (`POST/GET/DELETE /api/canvases/{canvas_id}/composer-attachments`) without modifying the SQLite schema, and SHALL forward attached images and files cleanly across Codex, Claude, and Gemini transports as well as queued follow-up turns.

#### Scenario: Upload and pass image attachment to Codex App Server and Claude control session
- **WHEN** a user uploads a PNG image (≤ 10 MiB) via `POST /api/canvases/{canvas_id}/composer-attachments` and submits a coding run referencing that attachment ID
- **THEN** the server validates the attachment resides within the active workspace's `.memcanvas/attachments/` directory
- **AND** forwards a native `localImage` block to Codex App Server (or `-i <path>` to Codex `exec`), a base64 `image` content block to Claude bidirectional `stream-json`, or an ACP `image` content block to Gemini ACP, along with attachment metadata in the compiled task packet

#### Scenario: Reject oversized files and unsafe attachment paths
- **WHEN** a client uploads an empty file, an image exceeding 10 MiB, a non-image file exceeding 25 MiB, or submits a run referencing an attachment ID outside the active workspace or with invalid characters
- **THEN** the server rejects the request with a 4xx validation error and writes no unsafe path to disk

### Requirement: T3-Aligned Quiet Composer Controls, Environment Strip, and Keyboard Workflows
The desktop composer SHALL eliminate layout-jumping chrome (plain-text plan popups, empty context rings, and duplicate running steer strips), align cleanly with the transcript lane (`--chat-content-max-width`), and present Base UI Portal-backed controls shared across Composer, Bot defaults, and Settings accounts via one reactive catalog store.

The toolbar SHALL keep the wide-screen bar calm and free of stray overflow buttons: the left side renders `+`, an icon-only Permission button (with Base UI Tooltip describing the active policy and warning tint on full-access/auto), and active-only mode chips (`Plan ×`, `Goal ×`), revealing `...` only when measured control widths genuinely overflow. The right side renders a single compact Model + Effort trigger (`[Agent Icon] <Model> · <Effort> ⌄`, shrinking to an icon on compact widths, with full accessible label naming executor, model, and effort), a conditional **real provider-reported** context usage ring (hidden whenever the active CLI has not reported an actual `context_window`, never falling back to MemCanvas's memory packet budget, formatted concisely like `16.2k / 1M (1.5%)` with a `90%` warning threshold, hiding stale readings on agent/model switch, and displaying injected memory packet usage separately below a divider), and a solid circular primary button with shortcut/disabled-reason Tooltip.

Whenever a catalog provides real models, daily model selection SHALL persist and auto-restore the user's last-used `(agent, model, effort)` across new sessions, Bot primary sessions, and desktop restarts, and SHALL NOT expose `CLI 默认` or `跟随 CLI` choices in the daily switcher or trigger (empty model strings never overwrite remembered preferences). Clicking the Model + Effort trigger SHALL open a compact 2-column Portal Switcher anchored cleanly above the composer (never covering editor text) featuring: a full-width top cross-agent model search bar (`↑`/`↓`/`Enter` switches across all detected agents in one step), a left Agent Icon Rail in canonical order (`codex, claude, agy, gemini, dsh, custom`, with signed-out/error status dots and non-destructive browsing until selection), a clean right model list (active Agent header with status badge, deduplicated Claude aliases and versioned display names, omitting `精选`/`默认` badges, folding superseded legacy models under `更多模型 (N)` while keeping active legacy/custom models visible, showing honest skeleton/signed-out/retry states without broken empty-use actions, and always offering one-step custom ID entry for the browsed agent), and a **bottom 38px draggable capsule EffortSlider** (Orca-style track with tick marks, follow-finger thumb, click/drag/arrow-key adjustment that keeps the popover open while sliding, immediate switch when sliding on another browsed agent, and an equal-height disabled track when the selected model advertises no efforts). Session runtime overrides (transport protocol, execution location, reset to auto) and "Manage local agents…" SHALL live cleanly in the switcher footer (and remain reachable via overflow when narrow) rather than inside `<details> Advanced` or a stray wide-screen `...` button.

Below the composer card in Git repositories, a quiet 22px workspace footer SHALL support one-click repo path copy, an in-place Portal Git Branch Picker (`GET /api/repo/git/branches`, `POST /api/repo/git/checkout`, safely warning during active runs or dirty worktree conflicts), and a `direct` vs `worktree` execution toggle.

#### Scenario: Clean idle and running composer layout without redundant bars
- **WHEN** the user opens a fresh session and types ordinary text
- **THEN** the user's last-used concrete `(agent, model, effort)` is automatically preloaded without displaying `CLI 默认`, no context usage ring is rendered until the CLI reports a real `context_window`, no stray `...` button appears on wide screens, no automatic "Plan from this message" bar pops up, and no extra bottom steer status bar expands the card during active runs

#### Scenario: Unified cross-CLI model search and 1-click effort switching
- **WHEN** the user opens the unified Portal Model + Effort switcher, types a cross-agent query (e.g., "opus" or "gpt"), or drags/clicks the bottom capsule EffortSlider
- **THEN** the Portal popover opens clear of the editor text without overlapping typed lines, cross-agent matches appear immediately while highlighting matching agents in the left rail, picking a model switches agent and model in one step and closes the popover, and dragging or clicking the capsule EffortSlider updates reasoning effort immediately without closing the switcher or showing `跟随 CLI`

#### Scenario: Real provider context usage ring without hardcoded budget fallback
- **WHEN** an active Codex, Claude, or ACP/Antigravity session emits real `coding.context_usage` with a model `context_window`, or when the user switches to a different agent/model before a new turn runs
- **THEN** the ring renders real `used / window` utilization (switching to warning color at `≥ 90%`) with MemCanvas's injected memory packet shown separately below a divider, never substitutes MemCanvas's compilation budget as a fake model window, and hides stale usage readings after switching agent or model until the new model reports usage

#### Scenario: Session runtime settings escape hatch in toolbar overflow menu
- **WHEN** a user needs to override session transport (`Auto / App Server / exec / ACP`), execution location, or reset runtime overrides to auto
- **THEN** "Session runtime settings…" is cleanly accessible from the unified switcher footer (and overflow menu on narrow screens) without cluttering the daily toolbar or model list

#### Scenario: Prompt history recall, shortcuts, and Git environment toggle
- **WHEN** the user presses `ArrowUp` in an empty composer, presses `Shift+Tab`, uses `Cmd/Ctrl+Shift+M/E/A`, or opens the below-composer Git branch picker
- **THEN** `ArrowUp` recalls previously sent prompts while preserving unsent drafts on `ArrowDown`, `Shift+Tab` cycles supported permission modes, `Cmd/Ctrl+Shift+M/E/A` open the switcher/effort/permission Portal popovers (with `E` guarded when no efforts exist), and the workspace footer switches local Git branches in place (blocking safely on active runs or dirty conflicts) and toggles `direct` vs `worktree`

### Requirement: Unified Attachment & Reference Pill Bar with Large-Paste Folding
The composer SHALL support whole-chat-pane drag-and-drop uploads, pasted screenshots with `#1`/`#2` numbered thumbnails, upload progress and failed-upload retry controls, in-lightbox click-to-annotate box/number markup that inserts the marked copy into the draft, auto-collapsed large text pastes (> 16 KiB) embedded as clickable inline `Pasted text` pills right in the editor stream, and inline atomic `@file`, `$skill`, and memory node pills without leaking raw `@HEAD:` syntax into editor text.

#### Scenario: Large paste auto-collapses into previewable snippet pill with raw-paste escape hatch
- **WHEN** the user pastes plain text exceeding 16 KiB into the Tiptap composer
- **THEN** the text is uploaded as a text snippet attachment rendered inline at the caret as a clickable `Pasted text` atomic pill (showing line count and size in preview), copying it restores full text, while holding `Shift` (`Cmd/Ctrl+Shift+V`) or pasting smaller text inserts inline verbatim

#### Scenario: Screenshot paste, drag-and-drop upload, and clean memory node pills
- **WHEN** the user pastes a screenshot, drops a local file anywhere over the chat pane, annotates a screenshot inside the lightbox, or inserts a file/skill/memory reference via `@`/`/` or "Add to chat"
- **THEN** numbered `#1`/`#2` image thumbnails appear with upload progress/retry and optional annotated copy insertion, file/skill/memory references render as clean inline atomic pills inside the editor text stream without raw `@HEAD:id` markup, and submitting the turn serializes all attachments and references accurately
