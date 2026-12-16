## 1. Domain Models & Capsule Composition Contracts

- [x] 1.1 Extend `CapsuleContract` in `packages/memcanvas-core/src/memcanvas/domain/models.py` with backward-compatible optional `assumptions` (`ContractAssumption`), `constraints` (`ContractConstraint`), and `dependencies` (`CapsuleDependency`), plus `CompositionFinding`, `CompilationReport`, `BudgetBucketUsage`, `NodeCompileDecision`, `MemoryProposal`, and `MemoryMaintenanceReport` models
- [x] 1.2 Update `CompositionEngine.pack_canvas` in `packages/memcanvas-core/src/memcanvas/engine/composition.py` to validate `source_node_ids` inside `assumptions`/`constraints` and auto-populate `contract.dependencies` from active nested Capsule nodes in the frozen snapshot
- [x] 1.3 Create `packages/memcanvas-core/src/memcanvas/engine/composition_validator.py` implementing zero-LLM L1 validation (transitive `DIAMOND_VERSION_SKEW` and structural checks) and zero-LLM L2 validation (`CONSTRAINT_KEY_CONFLICT`, `STALE_CAPSULE_IMPORT`, `UNSATISFIED_ASSUMPTION`)
- [x] 1.4 Implement opt-in L3 narrow semantic composition review in `composition_validator.py` (comparing only compact contract surfaces via `ProviderGateway` with structured JSON output and graceful fallback)
- [x] 1.5 Wire L1/L2 composition validation results into `CompositionEngine.import_capsule` responses and Canvas lint diagnostics, and add unit tests in `tests/test_composition_contracts.py` covering legacy deserialization, L1 diamond skew, L2 conflicts, and mocked L3 semantic review

## 2. Auditable Context Compiler & Workspace Routing

- [x] 2.1 Update `ContextCompiler.compile` in `packages/memcanvas-core/src/memcanvas/compiler/context_compiler.py` to exclude `status == "proposed"` nodes by default (with opt-in `include_proposed`) and replace single flat greedy packing with stratified token-budget allocation (protected floors for pinned, caveat/conflict, and decision/module strata)
- [x] 2.2 Populate structured `CompilationReport` (per-bucket token usage, per-node include/omit attribution with score breakdown, and active L1/L2 composition findings) on `CompiledContext` and inject active cross-capsule conflicts into compiled prompt output
- [x] 2.3 Implement revision-keyed in-memory LRU compilation cache in `ContextCompiler` keyed by `working_rev`, view pins, mounted Capsule/latest versions, query, budget, and options, with `report.cache_hit` reporting
- [x] 2.4 Implement scope-aware workspace routing `ContextCompiler.route_and_compile(actor_id, query, token_budget, ...)` ranking accessible Canvases via FTS5 + lexical/optional BGE relevance and returning routed Canvas attribution
- [x] 2.5 Add unit and regression tests in `tests/test_auditable_compiler.py` verifying caveat protection under tight budgets, `CompilationReport` accuracy, cache hit/invalidation on mutation, and scope isolation during `route_and_compile`

## 3. Unified Memory Service, Transactional Outbox & Memory Lifecycle

- [x] 3.1 Upgrade `SQLiteStore` (`packages/memcanvas-core/src/memcanvas/storage/sqlite_store.py`) to support transactional event outbox semantics (insert `EventRecord` inside active `transaction()` and flush `EventSubscriber` callbacks strictly after outermost `COMMIT`, clearing on `ROLLBACK`)
- [x] 3.2 Move `append_event` calls inside mutating `with self._store.transaction():` blocks across `CanvasEngine` and `CompositionEngine`
- [x] 3.3 Create `packages/memcanvas-core/src/memcanvas/engine/consolidation.py` implementing `propose_memory` (staging `status="proposed"` nodes/edges with FTS5/lexical/optional BGE near-duplicate detection recommending `create`, `update`, or `supersedes`), atomic `review_proposal` (`accept`/`reject` with `expected_rev` CAS), and zero-LLM `analyze_maintenance`
- [x] 3.4 Create `packages/memcanvas-core/src/memcanvas/application/service.py` (`WorkspaceApplicationService`) wired onto `MemCanvasWorkspace.service` unifying mutation, pack/import, composition validation, compile/route, drift sync, and proposal lifecycle across surfaces
- [x] 3.5 Refactor `packages/memcanvas-server/src/memcanvas_server/app.py` and `packages/memcanvas-mcp/src/memcanvas_mcp/server.py` to delegate through `WorkspaceApplicationService`, expose new REST endpoints (`/api/workspace/route-compile`, `/api/canvases/{id}/validate-composition`, `/api/canvases/{id}/proposals`, `/api/canvases/{id}/maintenance`), support optional `canvas_id` in `memcanvas_compile` and `memcanvas_propose` in MCP (≤ 10 tools total), and add `/ws/events?since_seq=` replay resumption
- [x] 3.6 Add backend integration tests in `tests/test_memory_lifecycle_and_service.py` verifying transactional outbox rollback safety, WS `since_seq` replay, REST vs MCP parity, proposal deduplication/supersession merge, and maintenance diagnostics

## 4. Desktop Workbench Context Inspector & Composition Diagnostics UI

- [x] 4.1 Extend `apps/desktop/src/api/types.ts` and `apps/desktop/src/api/client.ts` with typed `CompilationReport`, `CompositionFinding`, `compileCanvasContext`, `validateCanvasComposition`, and proposal review endpoints, plus `since_seq` cursor tracking on WebSocket reconnect
- [x] 4.2 Add transient compile-preview state (`activeCompileHighlight` and latest `CompiledContext`) to `useInspectorStore` / `useCanvasStore`, clearing overlays cleanly on panel close and flagging stale previews when `working_rev` changes
- [x] 4.3 Build `apps/desktop/src/features/inspector/ContextInspectorTab.tsx` (query input, budget presets, segmented mineral token-bucket bar, L1/L2 findings + opt-in L3 trigger, included/omitted/hint node lists with click-to-focus, and copyable compiled prompt) and integrate it into `RightInspector.tsx` and `TopBar.tsx`
- [x] 4.4 Add canvas highlight styling (`data-compile-state="included|omitted|hint"`) in `CanvasNodeCard.tsx` and `app.css`, and register `DIAMOND_VERSION_SKEW`, `CONSTRAINT_KEY_CONFLICT`, and `UNSATISFIED_ASSUMPTION` zh/en labels inside the compact TopBar Shield diagnostic popover
- [x] 4.5 Add Vitest component and store tests in `apps/desktop/src/features/inspector/ContextInspectorTab.test.tsx` covering live compile rendering, canvas highlight state, stale-preview invalidation, and TopBar composition conflict labels

## 5. Verification & Optional Benchmark Alignment

- [x] 5.1 Add `enable_contracts: bool = True` ablation toggle on `MemCanvasBackend` (`packages/memcanvas-core/src/memcanvas/backends/memcanvas_backend.py`) so evaluation scripts can run a fair `ModularMemory (w/o contracts)` comparison baseline
- [x] 5.2 Run full backend lint & tests (`uv run ruff check packages tests scripts && uv run pytest -v`), frontend build & tests (`npm --prefix apps/desktop run build && npm --prefix apps/desktop test`), and verify zero regressions across existing suites
