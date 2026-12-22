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
The desktop composer SHALL eliminate layout-jumping chrome (plain-text plan popups, empty context rings, and duplicate running steer strips), present separated Model and Effort pills backed by a single reactive catalog store shared across Composer, Bot defaults, and Settings accounts, render a lightweight Git branch and worktree toggle strip below the composer card in Git repositories, and support keyboard history recall and mode shortcuts.

The Model selector trigger SHALL display a compact `[Agent Icon] <Model>` label (`GPT-6.3-Astra` when explicit, `GPT-6.3-Astra · 默认` when following CLI default and resolved, or `CLI 默认` when unresolved) with a full accessible label naming executor, model, and default state. Its popover SHALL use a left Agent Icon Rail (browsing without persisting until a model or agent default is chosen) paired with a quiet searchable model list that omits redundant curated/default badges, preserves explicit Claude aliases while disambiguating duplicate display names via muted detail text, folds superseded legacy models behind a `更多模型 (N)` toggle while keeping any currently active legacy or custom model visible, shows honest skeleton/signed-out/retry states instead of fake models, and always offers one-step custom model ID submission for the active agent. Daily model selection SHALL omit the inline `<details> Advanced` block; session-level runtime overrides (transport protocol, execution location, reset to auto) SHALL live under a dedicated "Session runtime settings…" entry in the toolbar overflow menu, with a quiet "Manage local agents…" footer link in the model popover.

The Effort selector SHALL use a Codex/Antigravity-inspired progressive 4-bar intensity trigger icon (`currentColor`, `aria-hidden`) paired with a localized human-readable level label, opening a vertical `menuitemradio` menu (`min(100%, 300px)`, scrollable, keyboard-navigable with `ArrowUp`/`ArrowDown`/`Home`/`End`/`Enter`/`Esc`) ordered from weakest to strongest (`none/off → minimal → low → medium → high → xhigh → max → ultra → persistent`, preserving unknown values verbatim) with per-level intensity bars, 1-line descriptions, a "Follow CLI" option, and a trailing checkmark. Switching models SHALL preserve compatible effort values or reset to the new model's default without silently upgrading cost tiers, and keyboard shortcuts SHALL not open an empty effort popover when the active model advertises no efforts.

#### Scenario: Clean idle and running composer layout without redundant bars
- **WHEN** the user opens a fresh session and types ordinary text
- **THEN** no context usage ring is rendered while token counts are unknown, no automatic "Plan from this message" bar pops up above the composer, and no extra bottom steer status bar expands the card during active runs

#### Scenario: Unified cross-CLI model search and 1-click effort switching
- **WHEN** the user opens the model selector after live catalogs hydrate or push via WebSocket, browses the left Agent Icon Rail or searches across providers, and switches reasoning effort via the Effort pill
- **THEN** the Agent Icon Rail lets the user browse detected CLIs without mutating session state until selection, duplicate Claude aliases are disambiguated, superseded legacy models fold under `更多模型 (N)`, no `精选` badge or `<details> 高级选项` block clutters the menu, unlisted IDs can always be applied to the active agent in one click, and the adjacent Effort pill switches reasoning effort via a Codex/Antigravity vertical intensity-bar menu (with localized labels, 1-line descriptions, and a "Follow CLI" option) without freezing an implicit default model

#### Scenario: Session runtime settings escape hatch in toolbar overflow menu
- **WHEN** a user needs to override session transport (`Auto / App Server / exec / ACP`), execution location, or reset runtime overrides to auto
- **THEN** the toolbar overflow menu exposes a "Session runtime settings…" entry providing those controls cleanly without cluttering the daily model picker

#### Scenario: Prompt history recall, shortcuts, and Git environment toggle
- **WHEN** the user presses `ArrowUp` in an empty composer, presses `Shift+Tab`, or toggles the below-composer Git environment strip
- **THEN** `ArrowUp` recalls previously sent prompts while preserving any unsent draft on `ArrowDown`, `Shift+Tab` cycles supported permission modes, `Cmd/Ctrl+Shift+M/E/A` open the model/effort/permission popovers (with `E` guarded when no efforts exist), and the Git environment strip toggles `direct` vs `worktree` execution without opening Advanced options

### Requirement: Unified Attachment & Reference Pill Bar with Large-Paste Folding
The composer SHALL present pasted screenshots, dropped or picked files, auto-collapsed large text pastes (> 16 KiB), memory node references, and diff line notes inside one unified pill bar inside the composer card without leaking raw `@HEAD:` node syntax into the editor text.

#### Scenario: Large paste auto-collapses into previewable snippet pill with raw-paste escape hatch
- **WHEN** the user pastes plain text exceeding 16 KiB into the composer
- **THEN** the text is automatically uploaded as a text snippet attachment rendered as a removable pill showing line count and size, while holding `Shift` (`Cmd/Ctrl+Shift+V`) or pasting smaller text inserts inline verbatim

#### Scenario: Screenshot paste, drag-and-drop upload, and clean memory node pills
- **WHEN** the user pastes an image from the clipboard, drops a local file onto the composer card, or selects a canvas memory node via `@` or "Add to chat"
- **THEN** a clean thumbnail or removable pill chip appears inside the composer pill bar, raw `@[Title](canvas@HEAD:id)` markup is kept out of the text editor, and submitting the turn includes both uploaded attachments and serialized node references
