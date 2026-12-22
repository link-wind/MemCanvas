# t3-composer-attachments-and-controls Specification

## Purpose

Align MemCanvas's bottom chat composer with T3 Code's quiet, keyboard-driven, multimodal input workflow: removing visual jitter and duplicated chrome, splitting model and reasoning effort into lightweight pills with unified cross-CLI search, exposing an always-scannable Git branch and worktree environment strip, supporting prompt history and shortcuts, collapsing large pastes and memory references into clean atomic pills, and passing uploaded screenshots and files end-to-end across Codex, Claude, and Gemini CLIs.

## ADDED Requirements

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
The desktop composer SHALL eliminate layout-jumping chrome (plain-text plan popups, empty context rings, and duplicate running steer strips), present separated Model and Effort pills with unified cross-CLI search, render a lightweight Git branch and worktree toggle strip below the composer card in Git repositories, and support keyboard history recall and mode shortcuts.

#### Scenario: Clean idle and running composer layout without redundant bars
- **WHEN** the user opens a fresh session and types ordinary text
- **THEN** no context usage ring is rendered while token counts are unknown, no automatic "Plan from this message" bar pops up above the composer, and no extra bottom steer status bar expands the card during active runs

#### Scenario: Unified cross-CLI model search and 1-click effort switching
- **WHEN** the user opens the model selector and searches across providers (e.g. "sonnet" or "gpt")
- **THEN** available models from all detected CLIs appear grouped in a single searchable list, selecting a model switches both executor and model in one click, and the adjacent Effort pill switches reasoning effort in one click

#### Scenario: Prompt history recall, shortcuts, and Git environment toggle
- **WHEN** the user presses `ArrowUp` in an empty composer, presses `Shift+Tab`, or toggles the below-composer Git environment strip
- **THEN** `ArrowUp` recalls previously sent prompts while preserving any unsent draft on `ArrowDown`, `Shift+Tab` cycles supported permission modes, `Cmd/Ctrl+Shift+M/E/A` open the model/effort/permission popovers, and the Git environment strip toggles `direct` vs `worktree` execution without opening Advanced options

### Requirement: Unified Attachment & Reference Pill Bar with Large-Paste Folding
The composer SHALL present pasted screenshots, dropped or picked files, auto-collapsed large text pastes (> 16 KiB), memory node references, and diff line notes inside one unified pill bar inside the composer card without leaking raw `@HEAD:` node syntax into the editor text.

#### Scenario: Large paste auto-collapses into previewable snippet pill with raw-paste escape hatch
- **WHEN** the user pastes plain text exceeding 16 KiB into the composer
- **THEN** the text is automatically uploaded as a text snippet attachment rendered as a removable pill showing line count and size, while holding `Shift` (`Cmd/Ctrl+Shift+V`) or pasting smaller text inserts inline verbatim

#### Scenario: Screenshot paste, drag-and-drop upload, and clean memory node pills
- **WHEN** the user pastes an image from the clipboard, drops a local file onto the composer card, or selects a canvas memory node via `@` or "Add to chat"
- **THEN** a clean thumbnail or removable pill chip appears inside the composer pill bar, raw `@[Title](canvas@HEAD:id)` markup is kept out of the text editor, and submitting the turn includes both uploaded attachments and serialized node references
