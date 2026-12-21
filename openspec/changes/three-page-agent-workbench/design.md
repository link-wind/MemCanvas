## Context

See `proposal.md` for motivation and capability boundaries.

Key constraints in the current codebase (`HEAD 24ae68a`) directly shape this design:

- **SQLite concurrency model**: `SQLiteStore` (`packages/memcanvas-core/src/memcanvas/storage/sqlite_store.py`) uses a single connection guarded by `threading.RLock`, WAL mode, `busy_timeout = 5000`, and `BEGIN IMMEDIATE` transactions. `ConsolidationEngine.propose_memory()` currently invokes `embedder.embed(...)` inside `transaction()`.
- **Existing session & run tables**: `schema.py` already defines `agent_sessions`, `agent_runs`, and `agent_spans`, and `RunManager._active` already maps `run_id -> ActiveRun`. However, `useInspectorStore.ts` enforces a single global `activeStream`, `pendingApproval`, and `pendingQuestion`, and `AgentRunTab` does not explicitly create or pass `session_id` (relying on `historySinceByCanvas`).
- **Checkout & historical worktree lesson**: Commit `0387e95` intentionally removed an earlier 654-line `coding/worktree.py` and heavyweight merge UI (`docs/production_roadmap.md:280`, `tests/test_wave3_product_surface.py:145-163`). Current `coding/checkout.py` relies on a repo-wide exclusive lock (`lock_repository`) and before/after dirty fingerprints to attribute edits accurately.
- **Proposal & validator semantics**: `propose_memory` writes `status="proposed"` rows directly into `working_nodes` (bumping `working_rev` and appearing in snapshots), and `CompositionValidator` L1/L2 checks only mounted Capsules—not raw code diffs or natural-language redlines.
- **Desktop navigation & test suite**: `App.tsx` hosts one permanent `CanvasBoard` with global `Cmd/Ctrl+Z`/`Esc` listeners, `selectCanvas()` clears undo/replay/selection state, and 27 Vitest files plus `apps/desktop/e2e/smoke.spec.ts` assert existing Canvas, HITL, sidecar-recovery, and non-Git behaviors.

## Goals / Non-Goals

**Goals:**

- Keep Canvas contractual architecture memory as the product center (`Canvas` default → `Agents` → `Files & Git`) while giving multi-agent execution and code review dedicated full-stage real estate.
- Enable reliable concurrent multi-session agent runs with reconnect-safe streaming, unified approval/question recovery, and clean frontend state isolation.
- Re-introduce Git worktree isolation strictly bounded to parallel coding safety, accurate checkout-scoped diff attribution, guarded cleanup, and fast-forward-only merges.
- Support explicit, human-gated multi-node batch execution without corrupting semantic graph invariants, Git checkouts, or `working_rev` concurrency.

**Non-Goals:**

- Introducing PostgreSQL, Redis, or a distributed message broker (SQLite WAL with short transactions remains sufficient for local-first concurrency).
- Building a general-purpose Git conflict resolver, interactive rebase/squash UI, or automated cross-worktree integration-branch synthesis.
- Executing the raw semantic Canvas graph directly as an unfiltered workflow DAG, or auto-triggering recursive `trace_impact` re-run storms.
- Exposing local process spawning (`delegate_node_task`) over the standalone stdio `memcanvas-mcp` server in this change.

## Decisions

### Decision 1: Productize `agent_sessions` as Threads (No Duplicate `agent_threads` Table)

- **Choice**: Extend `agent_sessions` with additive columns (`executor TEXT NOT NULL DEFAULT 'builtin'`, `model TEXT NOT NULL DEFAULT ''`, `bound_node_ids_json TEXT NOT NULL DEFAULT '[]'`, `archived INTEGER NOT NULL DEFAULT 0`, `external_session_json TEXT NOT NULL DEFAULT '{}'`) and extend `agent_runs` with (`idempotency_key TEXT`, `checkout_id TEXT`, `artifacts_json TEXT NOT NULL DEFAULT '{}'`, `proposal_id TEXT`).
- **Session invariants**:
  - Explicit session CRUD APIs (`GET/POST /api/canvases/{canvas_id}/sessions`, `PATCH /api/agent/sessions/{session_id}`).
  - Reject missing or cross-canvas `session_id` with HTTP 404/422 instead of silently falling back to the latest session or un-sessioned runs.
  - Enforce at most one active run per `session_id` (HTTP 409 on overlap), while allowing multiple sessions on the same canvas or across canvases to run concurrently.
  - Store external CLI resume IDs inside `external_session_json` keyed by `(executor, repo_root, checkout_id)` so external sessions are never conflated with MemCanvas `session_id`.
- **Alternative considered**: Adding a separate `agent_threads` table. Rejected because maintaining four parallel IDs (`thread_id`, `session_id`, `run_id`, external CLI session ID) duplicates history compaction and complicates reload/recovery.

### Decision 2: Decoupled Launch + Run-Scoped `after_seq` SSE + Unified Inbox + Single App WS

- **Choice**:
  - Keep `POST /api/canvases/{canvas_id}/agent/runs` and `POST /api/canvases/{canvas_id}/coding/runs` as authoritative start endpoints accepting optional `idempotency_key` (scoped to `(session_id, idempotency_key)`). Existing `POST .../stream` endpoints remain backward-compatible wrappers.
  - Add `GET /api/agent/runs/{run_id}/events?after_seq=<n>` for reconnect-safe SSE streaming over a bounded per-run event buffer (`max_events`, dropping only old deltas after completion while retaining lifecycle/tool milestones).
  - Add `GET /api/agent/inbox` returning all pending approvals **and** pending `ask_user` questions across active runs, and include `pending_questions` in `GET /api/agent/runs/{run_id}`.
  - Keep run-scoped `seq` strictly separate from SQLite workspace `events.seq`. Retain **one** application-level WebSocket (`/ws/events`) in `App.tsx` that fans out workspace/canvas events to `useCanvasStore`, agent lifecycle/inbox invalidation events to `useAgentThreadsStore`, and repo/worktree events to `useRepoStore`.
- **Rationale**: Prevents duplicate runs when clients reconnect after network drops or page switches, and guarantees `ask_user` prompts survive page reloads.

### Decision 3: Short SQLite Transactions, Restart Semantics, and Canvas Deletion Guards

- **Choice**:
  - Move `embedder.embed(...)` in `ConsolidationEngine.propose_memory()` outside `SQLiteStore.transaction()`; forbid awaiting LLM calls, subprocesses, Git commands, or HITL futures inside any SQLite transaction.
  - Merge session creation/update and run registration into compact transactions; serialize semantic graph mutations per canvas via existing `expected_rev` CAS.
  - Keep `recover_orphaned_runs()` marking active runs `interrupted` on sidecar startup without replaying tool calls, and stamp a server instance ID / lease timestamp on active runs so multi-sidecar access to the same DB does not prematurely mark another live sidecar's run as orphaned.
  - Guard `delete_canvas` to reject deletion (HTTP 409) if the canvas has active runs or uncleaned managed checkouts unless cancelled/cleaned first.

### Decision 4: Three-Page Workbench Shell (`Canvas` → `Agents` → `Files & Git`) & Frontend Store Split

- **Choice**:
  - Add a 48px `ActivityRail` ordering **`Canvas` (default) → `Agents` → `Files & Git`** (restoring last page per workspace in localStorage; Settings at bottom; attention badges for active runs, inbox count, and drift count).
  - Keep Canvas mounted or preserve React Flow viewport state across page switches so switching back never forces an unexpected `fitView`. Add `focusCanvasNode(nodeId)` on `useCanvasStore` for same-canvas jumps without calling `selectCanvas()` (preserving undo/redo stack, replay state, and overlays). Scope `Cmd/Ctrl+Z`, redo, and `Escape` handlers in `App.tsx` to `activePage === "canvas"`.
  - Extract `useAgentThreadsStore` keyed by `sessionId` and `runId` (`sessionsById`, `runsById`, `activeRunBySession`, `draftsBySession`, `inboxById` keyed by `${runId}:${interactionId}`). Keep `AbortController` / EventSource handles in a non-store runtime controller map keyed by `runId`. Slim `useInspectorStore` to Node/Context/Corpus inspection only.
  - Extract `useRepoStore` for file tree, active file viewer, Git status, managed checkouts, and unified diff. Validate `(workspaceDir, clientInstance)` before committing async fetch results across workspace switches or sidecar restarts.
  - Enforce strict repository-root scoping on new `/api/repo/*` endpoints (`files`, `file`, `git/status`, `git/diff`)—accepting only repo-relative paths or registered `checkout_id`, rejecting symlinks/traversal outside the root, capping file/diff payload sizes, and gracefully hiding Git-only affordances when no Git repo is bound.

### Decision 5: Orthogonal Location × Permission Model & Bounded Managed Worktrees

- **Choice**:
  - Model `execution_location: Literal["direct", "worktree"] = "direct"` orthogonally to `permission_mode: Literal["read-only", "ask", "auto"]`.
  - Retain `lock_repository` single-writer exclusivity for `direct` writes (and take the same short repo lock during worktree creation, branch deletion, and merge so a merge never races a `direct` write).
  - Persist managed worktrees in `execution_checkouts` (`id`, `canvas_id`, `session_id`, `run_id`, `repo_root`, `worktree_path`, `branch_name`, `base_sha`, `target_branch`, `status`, `created_at`, `updated_at`), placed under a managed workspace subdirectory (`<workspace_dir>/checkouts/<checkout_id>`), validated before any delete/merge operation, and compatible with macOS/Linux/Windows path rules.
  - Scope `build_coding_task_packet`, `collect_execution_diff`, and post-run drift analysis to `env.workdir`. Unmerged worktrees surface `candidate_impact` / `candidate_drift` only and **never** overwrite main-canvas `code_ref` SHA-256 hashes.
  - **Merge & Discard guardrails**:
    - Merge requires: (1) managed checkout registered to active workspace, (2) no uncommitted/untracked edits inside the worktree, (3) clean target branch (not detached, no in-progress Git op, no dirty files), (4) non-destructive `git merge-tree` preflight, and (5) strict `--ff-only` advance onto verified target SHA. Any violation returns a structured diagnostic leaving both checkouts untouched.
    - Discard refuses deletion when uncommitted edits exist unless `force=true` is explicitly passed; merge and cleanup are separate operations.
  - **Honest adapter capabilities**: Expose each adapter's real permission/HITL behavior (e.g., headless ACP non-auto prompts remain explicitly flagged as non-interactive rather than promising uniform inbox approvals).

### Decision 6: Frozen Human-Gated Batch Plans & Layered Convergence

- **Choice**:
  - Add `orchestration_plans` (`id`, `canvas_id`, `title`, `status`, `max_concurrency`, `frozen_rev`, `created_at`, `updated_at`) and `plan_node_runs` (`id`, `plan_id`, `node_id`, `depends_on_node_ids_json`, `executor`, `model`, `execution_location`, `permission_mode`, `status`, `session_id`, `run_id`, `checkout_id`, `verification_status`, `proposal_id`, `stale`, `attempt`).
  - Plan creation accepts explicitly selected node IDs (optionally suggested by a Coordinator agent as an unexecuted draft). Suggested execution edges are derived by **reversing** `depends_on` edges (`A --depends_on--> B` schedules `B` before `A`); `implements` and epistemic edges provide context and acceptance criteria only. Confirming the plan freezes its node/dependency graph; mid-plan Canvas edits flag affected plan items as `stale` without altering running topology.
  - **Verification gates**: Independent ready nodes run up to `max_concurrency` (subject to `direct` single-writer exclusivity). Dependent nodes stay blocked until every upstream node is explicitly marked `verified` by the user (and merged if upstream ran in a coding `worktree`). Reaching `max_steps` or `run.completed` transitions a plan node to `awaiting_verification`, never directly to `verified`.
  - **Layered convergence**: Parallel runs write structured takeaways into `agent_runs.artifacts_json` rather than immediately invoking `propose_memory` (preventing concurrent `working_rev` CAS conflicts and dirty snapshots). Users trigger `POST /api/agent/runs/{run_id}/promote-proposal` to materialize a `MemoryProposal` checked against current target node hashes; Git merge state and SQLite proposal state are tracked independently; Capsule L1/L2 validation applies strictly at Capsule contract boundaries.
  - **Interactive impact re-dispatch**: `trace_impact` populates a selectable checklist of affected downstream nodes so users explicitly choose which nodes to re-dispatch into a new session or plan.

## Risks / Trade-offs

- **[Risk] Re-introducing Worktree maintenance overhead previously cut in `0387e95`** → Mitigation: Strictly bound Step 2 to managed checkout creation, diff inspection, guarded discard, and committed fast-forward-only merge; defer conflict resolution, rebase, squash, and automated integration branches.
- **[Risk] Frontend regressions across 27 Vitest suites and Playwright smoke journeys** → Mitigation: Land Step 0 (`useAgentThreadsStore` + explicit session/inbox protocol) under existing UI first; keep `LeftSidebar`, `NodeInspectorTab`, and `ContextInspectorTab` intact inside the Canvas page; preserve `CanvasBoard` viewport and page-scope global shortcuts.
- **[Risk] SQLite write contention under concurrent multi-session runs** → Mitigation: Move embedder inference out of transactions, keep run token streaming in memory (persisting only run/span/inbox milestones in short transactions), and bound per-run in-memory event buffers.
- **[Risk] Uncommitted worktree edits or partial "merged code / unmerged memory" states** → Mitigation: Refuse auto-merge when uncommitted edits exist, track Git checkout state separately from `proposal_id` state on runs/plan items, and allow recovering/promoting memory writeback independently after code merge.
- **[Risk] Legacy tests asserting 404 on old wave 3 worktree/session routes** → Mitigation: Introduce clearly scoped v0.4 routes (`/api/canvases/{id}/sessions`, `/api/repo/*`, `/api/checkouts/*`, `/api/canvases/{id}/plans*`) and explicitly update or replace superseded wave 3 assertions in Step 0/Step 2 tests.

## Migration Plan

1. **Additive SQLite Migrations**: Apply idempotent `ALTER TABLE` / `CREATE TABLE IF NOT EXISTS` statements in `SQLiteStore._ensure_schema_migrations()` so all existing local workspaces open cleanly with zero manual migration steps.
2. **Staged Delivery (Steps 0 → 3)**:
   - **Step 0** ships backend session/reconnect/inbox hardening and frontend `useAgentThreadsStore` while keeping the current UI green.
   - **Step 1** ships the `Canvas → Agents → Files & Git` shell and root-scoped read-only repo/diff endpoints with single-node dispatch.
   - **Step 2** ships orthogonal `worktree` execution and fast-forward-only merge behind explicit user selection (`direct` remains safe default).
   - **Step 3** ships frozen human-gated batch plans, run-artifact-to-proposal promotion, and interactive `trace_impact` re-dispatch.
3. **Rollback**: Because all new tables (`execution_checkouts`, `orchestration_plans`, `plan_node_runs`) and columns are additive and isolated from semantic snapshots, rolling back any stage leaves semantic Canvas data and Capsules untouched.
