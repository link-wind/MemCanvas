## Why

MemCanvas already provides a local-first spatial workbench, versioned Capsules, a zero-LLM intra-capsule Contract Linter, and a lean 9-tool MCP server, but its core memory engine still has three structural gaps that limit both long-horizon agent reliability and product/research differentiation:

1. **Capsules validate internal faithfulness only, not cross-capsule composition**: `import_capsule` only rejects containment cycles; mounting two Capsules with conflicting constraints/assumptions or skewed shared dependency versions (`db@v1` vs `db@v2`) goes undetected.
2. **`ContextCompiler` is single-canvas, flat-greedy, uncached, and invisible in the UI**: Callers must pre-select a `canvas_id`, large evidence/artifact nodes can crowd out caveats under tight budgets, there is no structured compilation attribution report or memoization cache, and `apps/desktop` never exposes `/api/canvases/{canvas_id}/compile` to users.
3. **Memory lifecycle & dual-surface write semantics remain manual and split**: Agents must manually author every node mutation without similarity-assisted consolidation (`supersedes`/update proposals), while `memcanvas-server` and `memcanvas-mcp` duplicate orchestration glue and emit `EventRecord` rows outside mutating SQLite transactions.

Deepening these core memory mechanisms—while keeping the built-in Agent Runtime lightweight and avoiding heavyweight formal DSLs or full Git-style branching—turns MemCanvas from a visual graph editor with memory tools into an auditable, compositional Memory OS for long-horizon coding and research agents.

## What Changes

- **Extend `CapsuleContract` (backward-compatible)** with optional `assumptions`, `constraints` (supporting optional structured `domain`/`key`/`value` anchors alongside natural language), and `dependencies` (`capsule_id@version` / `source_canvas_id@version`) so Capsules act as composable semantic modules rather than summary archives.
- **Introduce 3-tier `CompositionValidator`**:
  - **L1 Structural (zero-LLM, always-on)**: Cycle checks, dangling refs, and deterministic **diamond dependency version-skew detection** across mounted Capsules.
  - **L2 Constraint/Assumption Compatibility (zero-LLM, always-on)**: Deterministic key/polarity conflict checks, outdated/superseded upstream Capsule alerts, and unsatisfied required assumptions across co-mounted Capsules.
  - **L3 Semantic Conflict Review (opt-in / on-demand)**: Narrow LLM pairwise comparison strictly over `constraints + caveats` vs `assumptions + key_claims` to catch implicit semantic contradictions without scanning full graphs.
- **Upgrade `ContextCompiler` into an auditable Workspace-level compiler**:
  - Add workspace-level `route_and_compile(query, token_budget)` across accessible Canvases and Capsules (while preserving direct single-canvas `compile`).
  - Replace single flat greedy packing with **stratified budget allocation** (protected floors for `Pinned`, `Conflicts/Caveats`, and `Decisions` before greedy fill of modules/artifacts/evidence).
  - Return a structured **`CompilationReport`** (per-bucket token usage, per-node include/omit attribution, detected composition conflicts, expansion hints) and add a revision-keyed in-memory compilation cache invalidated on `working_rev` or imported Capsule changes.
- **Add Workbench Context Inspector (`apps/desktop`)**: Connect the desktop/web UI to `/api/canvases/{canvas_id}/compile` with interactive query/budget controls, a segmented token-bucket bar, canvas node highlight overlay (included / omitted / expansion-hinted), and raw compiled prompt preview.
- **Add lightweight Memory Lifecycle & Proposed Changesets**:
  - Reuse existing `NodeStatus = "proposed"` and `EdgeStatus = "proposed"` to support `propose_memory` (candidate extraction/ingestion with FTS5 + optional BGE similarity deduplication that suggests `update` or `supersedes` links instead of duplicate nodes) plus atomic `accept` / `reject` merge operations.
  - Add deterministic zero-LLM maintenance checks for stale code refs, unarchived superseded nodes, and outdated mounted Capsules.
- **Unify `WorkspaceApplicationService` & Atomic Event Outbox**:
  - Extract a shared service facade inside `memcanvas-core` consumed by both `memcanvas-server` (FastAPI) and `memcanvas-mcp` (stdio MCP) so validation, drift checks, and mutation semantics stay identical.
  - Write `events` rows **inside** the mutating SQLite transaction (`outbox` guarantee) and add WebSocket `since_seq` replay on reconnect.
- **Research Baseline Alignment (optional follow-on verification)**: Add a fair `ModularMemory (no contracts)` ablation toggle to the existing evaluation harness so contract validation and cross-capsule checks can be measured independently of modular graph chunking.

## Capabilities

### New Capabilities

- `capsule-composition-contracts`: Backward-compatible `CapsuleContract` interface extensions (`assumptions`, `constraints`, `dependencies`) and 3-tier cross-capsule composition validation (L1 diamond version-skew & structural integrity, L2 deterministic constraint/assumption compatibility, opt-in L3 narrow semantic conflict review).
- `auditable-context-compilation`: Workspace-level memory routing (`route_and_compile`), stratified token-budget allocation with caveat/decision protection floors, revision-keyed compilation memoization, structured `CompilationReport`, and the desktop Workbench **Context Inspector** UI.
- `memory-lifecycle-consolidation`: Proposed-changeset memory ingestion (`status="proposed"`) with FTS5/BGE near-duplicate detection (`update` / `supersedes` linking), atomic accept/reject merge, and deterministic zero-LLM staleness maintenance diagnostics.
- `unified-memory-service`: Shared `WorkspaceApplicationService` facade across FastAPI and MCP surfaces, in-transaction SQLite event outbox guarantees, and WebSocket `since_seq` event resumption.

### Modified Capabilities

<!-- No existing specs under openspec/specs/ yet; all capabilities above establish the initial spec baseline. -->

## Impact

- **`packages/memcanvas-core`**:
  - `domain/models.py`: Additive optional fields on `CapsuleContract`, new `CompositionFinding`, `CompilationReport`, `MemoryProposal`, and `MemoryMaintenanceReport` models (100% backward-compatible with existing SQLite JSON rows).
  - `engine/composition.py` + new `engine/composition_validator.py`: Cross-capsule L1/L2/L3 validation wired into `import_capsule`, `pack_canvas`, and workspace lint.
  - `compiler/context_compiler.py`: Stratified budget allocator, `route_and_compile`, `CompilationReport`, and revision-keyed LRU cache.
  - New `engine/consolidation.py` and `application/service.py`: Proposed changeset deduplication/merge and unified service layer.
  - `storage/sqlite_store.py`: In-transaction event writes (`append_event` inside `transaction()`), no breaking SQLite table migrations required.
- **`packages/memcanvas-server`**:
  - `app.py`, `schemas.py`, `state.py`: Delegate mutations/queries to `WorkspaceApplicationService`, expose `/api/workspace/route-compile`, `/api/canvases/{id}/validate-composition`, `/api/canvases/{id}/proposals`, and WebSocket `since_seq` resume.
- **`packages/memcanvas-mcp`**:
  - `server.py`: Delegate to `WorkspaceApplicationService`; extend `memcanvas_compile` to accept optional `canvas_id` (enabling workspace routing) and add `memcanvas_propose` (or action mode on `memcanvas_mutate`) to keep MCP surface lean (≤ 10 tools).
- **`apps/desktop`**:
  - `src/api/client.ts`, `src/api/types.ts`, `src/stores/`: Typed compile report, composition diagnostics, and proposal review state.
  - `src/features/inspector/` & `src/features/canvas/`: New **Context Inspector** panel/tab, canvas compile-highlight overlay, and cross-capsule conflict badges in TopBar diagnostics & Capsule cards.
- **Tests & Benchmarks**:
  - Unit/integration tests across `tests/` and `apps/desktop/src/` covering L1/L2/L3 composition validation, stratified compilation & cache invalidation, proposal dedup/merge, outbox atomicity, and Context Inspector UI.
  - Optional ablation toggle (`enable_contracts=False`) in `memcanvas/backends/memcanvas_backend.py` for `ModularMemory (w/o contracts)` benchmarking.
