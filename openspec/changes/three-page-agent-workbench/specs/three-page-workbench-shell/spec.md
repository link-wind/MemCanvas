## Purpose

Reorganizes the desktop workbench into a Canvas-centered three-page navigation shell (`Canvas` → `Agents` → `Files & Git`) with state-preserving cross-page deep links and root-scoped repository inspection.

> **v0.4 Supersession Note**: The default landing page requirement below is superseded by `agent-first-desktop-workbench` (`parallel-execution-desk`), which promotes **Bot Home** to the default workspace entry while retaining Canvas, Agents, and Files & Git plus a reversible fallback preference (`mc:defaultEntry`) and all cross-page deep-link semantics.

## ADDED Requirements

### Requirement: Three-page primary navigation with Canvas as default
The desktop workbench SHALL provide a persistent 48px primary navigation rail ordering three top-level pages as **Canvas**, **Agents**, and **Files & Git**, with **Canvas** as the default landing page for new workspaces. The rail SHALL display non-intrusive attention indicators for active runs, pending approvals or questions, and detected code drift.

#### Scenario: Opening a workspace defaults to Canvas with live attention badges
- **WHEN** a user opens a workspace for the first time while no previous page preference is stored
- **THEN** the workbench opens on the Canvas page and displays badge counts on the Agents and Files & Git rail icons whenever pending approvals, active runs, or stale code references exist

#### Scenario: Non-Git and research workspaces degrade Files & Git cleanly
- **WHEN** the active workspace has no bound Git repository
- **THEN** Git-only diff and branch controls are hidden or clearly marked unavailable while Canvas, Agents, and corpus/artifact workflows continue operating without error

### Requirement: Wide-stage multi-session Agents page
The Agents page SHALL provide a dedicated multi-session workspace containing an approval/question inbox, a session list with live status indicators, a wide conversation and tool-trace stage, bound Canvas node tags, honest per-adapter permission capability indicators, and an optional context/diff/writeback side drawer. Switching between pages or sessions SHALL preserve active streams and unsent message drafts.

#### Scenario: Switching pages preserves concurrent runs and drafts
- **WHEN** a user starts an agent run on the Agents page, types an unsent draft in a second session, switches to the Canvas and Files & Git pages, and returns to Agents
- **THEN** the running stream continues uninterrupted, completed events are visible, and the second session's draft remains intact

#### Scenario: Adapter permission capabilities are disclosed accurately
- **WHEN** a user selects an external coding adapter whose transport does not support interactive mid-run approval prompts
- **THEN** the Agents page displays that adapter's supported permission modes accurately and does not present unsupported interactive approval guarantees

### Requirement: Root-scoped Files & Git inspection with bidirectional Canvas linking
The system SHALL expose read-only repository file tree, file content preview, Git status, and unified Diff endpoints strictly bounded to the workspace's bound repository root or registered managed checkouts. The Files & Git page SHALL display bound Canvas node indicators and drift status on files, allow mounting a selected line range as a `code_ref` attachment on a Canvas node, and allow jumping directly to linked Canvas nodes or AST/graph impact views.

#### Scenario: Path traversal and symlinks outside repository root are rejected
- **WHEN** a client requests a file listing or file content resolving outside the bound repository root or a registered checkout via relative traversal or symlinks
- **THEN** the server rejects the request with a permission or validation error and returns no filesystem data

#### Scenario: Mounting selected code lines attaches a fingerprinted code reference
- **WHEN** a user selects a line range in the Files & Git code viewer and attaches it to a target Canvas node
- **THEN** the system persists a `code_ref` attachment with file path, line range, and SHA-256 fingerprint, and the file immediately shows its linked Canvas node badge

### Requirement: State-preserving cross-page navigation and page-scoped shortcuts
Navigating from Agents or Files & Git to a node on the currently active Canvas SHALL focus and highlight that node without wiping undo/redo history, replay mode, or viewport state. Switching away from Canvas and back SHALL preserve the Canvas viewport, and Canvas-specific keyboard shortcuts (`Cmd/Ctrl+Z`, redo, `Escape`) SHALL only act when Canvas is the active page.

#### Scenario: Same-canvas node jump preserves undo history
- **WHEN** a user makes an edit on Canvas A, navigates to Files & Git, and clicks a linked node belonging to Canvas A
- **THEN** the workbench switches to Canvas A, focuses the target node, and retains the user's undo/redo history

#### Scenario: Undo shortcut on Files & Git does not mutate hidden Canvas
- **WHEN** the user presses `Cmd/Ctrl+Z` while viewing the Files & Git page
- **THEN** the hidden Canvas graph is not undone or mutated
