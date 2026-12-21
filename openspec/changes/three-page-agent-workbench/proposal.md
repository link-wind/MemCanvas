## Why

MemCanvas already provides an auditable contractual memory engine (`CanvasEngine`, versioned Capsules, L1/L2/L3 `CompositionValidator`, stratified `ContextCompiler`, `ConsolidationEngine`), a dual REST/MCP surface, and headless coding adapters (`Claude Code`, `Codex CLI`, `ACP`). However, its desktop workbench and execution layer still constrain real multi-agent workflows in three structural ways:

1. **Single-stage UI bottlenecks agent execution and code verification**: `AgentRunTab` is squeezed into the narrow `RightInspector` alongside `NodeInspectorTab` and `ContextInspectorTab`, `useInspectorStore` tracks a single global `activeStream`/`pendingApproval`, and users have no dedicated workspace view to inspect repository files, code-reference drift, or Git diffs alongside linked architecture nodes.
2. **Session lifecycle and stream resumption are incomplete**: `agent_sessions` exists in SQLite but the frontend does not explicitly create/switch/pass `session_id` (relying on `historySinceByCanvas`), `POST .../stream` couples task launch with SSE subscription (risking duplicate runs on reconnect), `publish_raw()` agent events bypass durable replay, and pending `ask_user` prompts cannot be recovered cleanly across reloads.
3. **Coding execution is serialized on one checkout without structured multi-node dispatch**: `lock_repository` rightly prevents concurrent direct edits to the bound working tree, leaving no safe way to run parallel coding agents on distinct architecture nodes or execute a human-approved batch plan across dependent nodes without risking file/merge corruption or premature memory mutations.

Upgrading MemCanvas into a **Canvas-centered three-page workbench (`Canvas` → `Agents` → `Files & Git`)** backed by productized concurrent sessions, reconnect-safe streaming, strictly scoped Git worktree isolation, and human-gated multi-node orchestration keeps contractual architecture memory as the product center while unlocking practical multi-agent execution.

## What Changes

- **Productize `agent_sessions` & Reconnect-Safe Run Protocol (Step 0 — Foundation)**:
  - Reuse and extend `agent_sessions` as first-class user-visible threads (explicit `session_id` CRUD, default agent/model, bound Canvas nodes, archive state; **no duplicate `agent_threads` table** and no silent cross-canvas fallback).
  - Decouple task launch (`POST .../agent/runs` and `POST .../coding/runs` with optional `idempotency_key`) from stream subscription via `GET /api/agent/runs/{run_id}/events?after_seq=...` and add `GET /api/agent/inbox` returning all active pending HITL approvals **and** `ask_user` questions.
  - Extract a dedicated frontend `useAgentThreadsStore` keyed by `session_id` / `run_id` (isolating concurrent streams, drafts, approvals, and questions from `useInspectorStore`), keeping a single app-level WebSocket dispatcher.
  - Move blocking `embedder` inference out of `SQLiteStore.transaction()` in `ConsolidationEngine` and enforce short SQLite write transactions.
- **Introduce Three-Page Workbench Shell (`Canvas` → `Agents` → `Files & Git`) (Step 1)**:
  - Add a 48px `ActivityRail` with **`Canvas` as default landing page** (restoring last page on reopened workspaces, showing attention badges for running tasks, pending approvals/questions, and code drift, and hiding Git-only controls in non-Git/research workspaces).
  - **Canvas Page**: Keep `CanvasBoard`, `LeftSidebar`, `NodeInspectorTab`, and `ContextInspectorTab` intact; add node-level agent dispatch actions, lightweight active-run badges, viewport preservation across page switches, page-scoped keyboard shortcuts (`Cmd/Ctrl+Z`, `Esc`), and non-destructive `focusCanvasNode()` cross-page navigation.
  - **Agents Page**: Promote agent execution to a wide-stage multi-session workspace with a unified Approval/Question Inbox, session list, bound Canvas node chips, per-adapter permission capability disclosure, and an optional right-hand Context/Diff/Writeback drawer.
  - **Files & Git Page**: Add strictly root-scoped repository file tree (`GET /api/repo/files`), file viewer (`GET /api/repo/file`) with line-range selection to attach Canvas `code_ref` links, reverse lookup to linked Canvas nodes + AST/`trace_impact`, and Git status / unified Diff inspection (`GET /api/repo/git/status`, `GET /api/repo/git/diff`).
- **Add Controlled Parallel Worktree Execution (Step 2)**:
  - Split execution location (`direct` | `worktree`) orthogonally from permission mode (`read-only` | `ask` | `auto`), preserving `lock_repository` single-writer exclusivity on `direct` checkouts while enabling concurrent coding runs inside managed Git worktrees persisted in `execution_checkouts`.
  - Bind coding diff/drift computation to the run's own checkout so unmerged worktrees surface candidate impact without mutating main-canvas `code_ref` hashes.
  - Support worktree diff inspection, retention, guarded cleanup/discard (managed worktrees only, never silently deleting unreviewed uncommitted edits), and strictly gated **committed, clean, fast-forward-only merge** using non-destructive `git merge-tree` preflight (explicitly excluding general conflict resolution, rebase, and squash).
- **Add Human-Gated Batch Canvas Orchestration (Step 3)**:
  - Add `orchestration_plans` and `plan_node_runs` tables so users (or a Coordinator agent proposing a draft plan) can select executable Canvas nodes, review a frozen dependency plan derived from reversed `depends_on` order (`implements` treated as context/acceptance only), and run independent nodes in batches with explicit human verification gates before unlocking downstream dependents.
  - Store parallel worker takeaways as structured run artifacts first; materialize `MemoryProposal` writes only when the user accepts writeback (decoupling Git merge completion from SQLite memory acceptance, and separating Git/test verification, node hash/proposal review, and Capsule L1/L2 validation).
  - Wire `trace_impact` into an interactive "Affected Nodes → Select → Re-dispatch" drawer instead of automatic recursive re-runs.

### Explicit Non-Goals (Deferred)

- No separate `agent_threads` entity duplicating `agent_sessions`.
- No heavyweight general-purpose Git merge/rebase/conflict-resolution UI (deliberately avoided after wave 3 `0387e95`).
- No automatic execution of the raw semantic graph as an unfiltered workflow DAG, and no automatic recursive `trace_impact` re-execution storms.
- No external MCP `delegate_node_task` spawning local coding processes until cross-process authorization, budgets, and cancellation ownership are designed separately.

## Capabilities

### New Capabilities

- `concurrent-agent-sessions`: Productized `agent_sessions` thread lifecycle, idempotent run launch decoupled from `after_seq` SSE resumption, unified approval/question inbox (`GET /api/agent/inbox`), short-transaction SQLite concurrency hygiene, and multi-stream frontend `useAgentThreadsStore`.
- `three-page-workbench-shell`: 48px `ActivityRail` navigation (`Canvas` default → `Agents` → `Files & Git`), wide-stage multi-session Agents workspace, root-scoped Files & Git viewer/diff workbench with `code_ref` mounting and reverse Canvas lookup, and state-preserving cross-page navigation & scoped shortcuts.
- `isolated-worktree-execution`: Orthogonal location (`direct` | `worktree`) and permission (`read-only` | `ask` | `auto`) execution model, managed `execution_checkouts` persistence, checkout-scoped diff/candidate-drift reporting, guarded discard/cleanup, and fast-forward-only preflighted merge.
- `controlled-canvas-orchestration`: Frozen user-approved `orchestration_plans` / `plan_node_runs` over explicitly selected Canvas nodes, reversed `depends_on` execution ordering with human verification gates, decoupled run-artifact-to-`MemoryProposal` writeback, and interactive `trace_impact` re-dispatch selection.

### Modified Capabilities

<!-- No baseline specs exist under openspec/specs/ yet; all capabilities above establish delta specs for this change. -->

## Impact

- **`packages/memcanvas-core`**:
  - `storage/schema.py` & `storage/run_repo.py`: Additive schema migrations on `agent_sessions` and `agent_runs`; new `execution_checkouts`, `orchestration_plans`, and `plan_node_runs` tables (strictly isolated from semantic `snapshots` and `working_rev`).
  - `engine/consolidation.py`: Move `embedder.embed(...)` outside `SQLiteStore.transaction()` to prevent long write locks under concurrent sessions.
  - `engine/repo_sync.py`: Expose repo-root-scoped file tree, file read with node backlinks, and Git unified diff helpers.
- **`packages/memcanvas-server`**:
  - `app.py`, `schemas.py`, `state.py`, `run_manager.py`: Explicit session endpoints, `GET /api/agent/runs/{id}/events?after_seq=...`, `GET /api/agent/inbox`, `/api/repo/*` endpoints, worktree lifecycle endpoints, and `/api/canvases/{id}/plans*` orchestration endpoints.
  - `coding/checkout.py`, new `coding/worktree.py`, `coding/packet.py`, `coding/runner.py`: Checkout-aware execution environments (`direct` vs managed `worktree`) while keeping `direct` exclusive repo locking intact.
  - New `orchestration/` package: Frozen plan builder, human-gated batch scheduler, and recovery handling decoupled from `run_manager.py`.
- **`apps/desktop`**:
  - `src/stores/`: New `useAgentThreadsStore.ts` and `useRepoStore.ts`; `activePage` + cross-page jump actions in `useWorkspaceStore.ts`; non-destructive `focusCanvasNode()` in `useCanvasStore.ts`; slimmed `useInspectorStore.ts`.
  - `src/components/ActivityRail.tsx`, `src/features/agents/`, `src/features/repo/`, `src/features/canvas/`, `src/App.tsx`: Three-page layout, unified Inbox, Files & Git viewer/diff UI, node dispatch/status badges, and page-scoped keyboard shortcuts.
- **Tests**:
  - Backend tests in `tests/` covering session/run reconnect, inbox recovery, checkout exclusivity vs worktree parallelism, fast-forward merge guards, and batch plan gating (updating wave 3 404 assertions where new managed checkout routes intentionally replace legacy routes).
  - Frontend Vitest & Playwright tests verifying multi-session concurrency across page switches, approval/question isolation, Canvas viewport/undo preservation, and non-Git workspace degradation.
