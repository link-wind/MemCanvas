## Context

See `proposal.md` for motivation and scope, and `specs/*/spec.md` for behavioral contracts.

MemCanvas's current architecture already separates semantic state (`canvases`, `working_nodes`, `working_edges`, `snapshots`, `capsules`, `capsule_imports`), visual state (`canvas_view_state`), and durable Agent execution telemetry (`agent_runs`, `agent_spans`) inside a single local-first SQLite WAL + FTS5 database (`packages/memcanvas-core/src/memcanvas/storage/schema.py`). Furthermore, `ServerState.poll_external_events()` (`packages/memcanvas-server/src/memcanvas_server/state.py`) already tails committed `events.seq` rows from external MCP processes onto WebSocket subscribers.

Four codebase realities directly shape this design:
1. `CapsuleContract` (`domain/models.py`) is serialized as JSON in `capsules.contract_json`, so additive optional fields with defaults require **zero SQLite schema migrations** and stay 100% backward-compatible with existing workspaces.
2. `NodeStatus` and `EdgeStatus` already declare `"proposed"` alongside `"active"` and `"archived"` (`domain/models.py`), and `ContextCompiler` already filters working edges to `status == "active"`—so proposed changesets need only filter `node.status == "active"` in compilation rather than introducing separate staging tables.
3. `SQLiteStore.append_event()` is currently called *outside* `with self._store.transaction():` in `CanvasEngine` and `CompositionEngine`, creating a narrow crash window between data commit and event persistence.
4. `POST /api/canvases/{canvas_id}/compile` already exists in `memcanvas_server/app.py`, yet `apps/desktop/src/` has zero client calls or UI views exposing compiled context.

## Goals / Non-Goals

**Goals:**
- Elevate Capsules into composable semantic modules with zero-LLM L1/L2 cross-capsule validation and opt-in narrow L3 semantic review.
- Make `ContextCompiler` the auditable workspace-level memory entry point with protected caveat/decision budget floors, revision-keyed memoization, structured attribution reports, and an interactive Workbench **Context Inspector**.
- Deliver a lightweight active memory lifecycle (proposed changesets + similarity deduplication + deterministic staleness checks) without background LLM daemons.
- Unify REST and MCP orchestration through a shared `WorkspaceApplicationService` facade with transactional event outbox guarantees and WebSocket `since_seq` resumption.
- Preserve 100% backward compatibility with existing SQLite workspaces, existing REST/MCP payloads, and the slim 9–10 tool MCP footprint.

**Non-Goals:**
- Building a formal verification DSL or SMT constraint solver for `CapsuleContract` (LLMs author contracts unreliably if forced into rigid logic syntax).
- Implementing full Git-style multi-branch history, three-way merge trees, or distributed consensus (staged `proposed` changesets cover multi-agent review at a fraction of the complexity).
- Expanding the built-in `AsyncAgentRuntime` into a general shell/IDE agent harness or running always-on background LLM consolidation loops.
- Reorganizing `packages/memcanvas-core` directories purely for aesthetics; new modules (`engine/composition_validator.py`, `engine/consolidation.py`, `application/service.py`) slot cleanly beside existing engines.

## Decisions

### Decision 1: Semi-structured, backward-compatible `CapsuleContract` extensions
Extend `CapsuleContract` in `packages/memcanvas-core/src/memcanvas/domain/models.py` with three optional defaulted fields:
- `assumptions: list[ContractAssumption]` — `{statement: str, domain: str | None = None, key: str | None = None, expected_value: str | None = None, required: bool = False, source_node_ids: list[str] = []}`
- `constraints: list[ContractConstraint]` — `{statement: str, domain: str | None = None, key: str | None = None, value: str | None = None, severity: Literal["hard", "soft"] = "hard", source_node_ids: list[str] = []}`
- `dependencies: list[CapsuleDependency]` — `{capsule_id: str, source_canvas_id: str, source_version: int, reason: str = ""}`

**Rationale:** Natural-language `statement` guarantees LLMs can author contracts effortlessly during `pack_canvas`, while optional `(domain, key, value)` anchors enable deterministic zero-LLM L2 compatibility checks when precision matters (e.g., `domain="storage", key="write_concurrency", value="single_writer"`). During `pack_canvas`, active imported Capsule nodes inside the snapshot are automatically merged into `contract.dependencies` so transitive version provenance is always captured even if the caller omits them.

**Alternatives considered:**
- *Formal predicate/JSON-Schema logic contracts*: Rejected because authoring friction causes agents to skip or hallucinate predicates.
- *Breaking rename of `caveats_and_assumptions`*: Rejected to preserve compatibility with existing workspaces, benchmarks, and MCP clients. Existing `caveats_and_assumptions` continues to work unchanged and is also fed into L3 semantic review.

### Decision 2: Three-tier `CompositionValidator` (`engine/composition_validator.py`)
Separate cross-capsule composition checking into a dedicated module called by `CompositionEngine.import_capsule`, `ContextCompiler.compile`, and Canvas diagnostics (`GET /api/canvases/{id}` / `memcanvas_overview`):
- **L1 Structural (zero-LLM, always-on)**:
  - Traverse every Capsule mounted on `canvas_id` recursively through `contract.dependencies` and frozen snapshot Capsule nodes to build a map `source_canvas_id -> set[(version, importer_chain)]`.
  - Whenever any `source_canvas_id` appears with `len(versions) > 1`, emit `CompositionFinding(tier="L1", code="DIAMOND_VERSION_SKEW", severity="warning", ...)`.
- **L2 Deterministic Compatibility (zero-LLM, always-on)**:
  - Index all anchored `constraints` and `assumptions` across co-mounted Capsules by normalized `(domain.lower(), key.lower())`. If two distinct Capsules declare incompatible values (`value != other_value`), emit `CONSTRAINT_KEY_CONFLICT` (`severity="error"` when either side is `hard`, else `"warning"`).
  - Compare each mounted Capsule's `source_version` against the latest published Capsule for `source_canvas_id`; emit `STALE_CAPSULE_IMPORT` when outdated.
  - Check `required=True` assumptions with `(domain, key)` against provided constraints/claims on co-mounted Capsules; emit `UNSATISFIED_ASSUMPTION` when no matching provider exists.
- **L3 Narrow Semantic Review (opt-in only, via explicit endpoint/flag)**:
  - Collect compact JSON summaries containing *only* `(capsule_id, title, constraints, caveats_and_assumptions, assumptions, key_claims)` for co-mounted Capsules (typically < 800 tokens total).
  - Invoke `ProviderGateway` with strict structured JSON output schema to return `SEMANTIC_CONTRACT_CONFLICT` findings citing both `capsule_id`s and conflicting statements. Never triggered implicitly by normal CRUD or default `compile`.

**Rationale:** L1 + L2 run in < 5 ms with zero API cost and catch the highest-signal structural and key-anchored bugs deterministically. L3 closes the semantic blind spot of unlinked contradictions while bounding token cost strictly to contract surfaces rather than full node histories.

### Decision 3: Stratified Budget Allocation, Workspace Routing & Revision Cache in `ContextCompiler`
1. **Exclude `proposed` nodes by default**: Change `ContextCompiler.compile` working-node filter from `n.status != "archived"` to `n.status == "active"` (with an opt-in `include_proposed: bool = False` flag) so unreviewed memory proposals never pollute live agent prompts.
2. **Stratified allocation order** (strictly within `token_budget`):
   - **Bucket 0 (`header` + `scope_mask` + `composition_conflicts`)**: Always emitted first so active L1/L2 cross-capsule conflicts are impossible to silently truncate.
   - **Bucket 1 (`pinned`)**: Up to 35% of remaining budget (always honored for explicitly pinned nodes that fit).
   - **Bucket 2 (`caveats_and_conflicts`)**: Reserved minimum floor of **20%** of remaining budget for nodes incident to active `contradicts`, `qualifies`, or `supersedes` edges plus Capsules carrying undisclosed `system_caveat_refs`. Unused floor rolls into subsequent buckets.
   - **Bucket 3 (`decisions_and_modules`)**: Reserved minimum floor of **25%** for `decision`, `question`, `module`, and `capsule` nodes ranked by existing interpretable relevance/dependency/focus score.
   - **Bucket 4 (`evidence_and_artifacts`)**: Greedy fill of remaining budget by score (`artifact`, `evidence`, `claim`, `reference`, plus any spillover from Buckets 2–3).
   - **Bucket 5 (`relations_and_hints`)**: Reserved tail (up to 25% of budget) for edges linking included nodes and Capsule `ExpansionHint`s.
3. **Structured `CompilationReport`**: Attach `report: CompilationReport` (optional field on `CompiledContext` for backward compatibility) with `routed_canvases`, `buckets: list[BudgetBucketUsage]`, `node_decisions: list[NodeCompileDecision]` (`node_ref`, `title`, `kind`, `bucket`, `tokens`, `score`, `decision`, `reason`), `composition_findings`, and `cache_hit: bool`.
4. **Workspace routing (`route_and_compile`)**:
   - Query accessible Canvases via `ScopeManager.accessible_canvas_ids(actor_id, ...)`.
   - Score each Canvas using SQLite FTS5 hits across `fts_nodes`, Canvas title/description term overlap, optional cached BGE query similarity, and active `question`/`blocked`/caveat boosts.
   - Select top 1–3 Canvases (splitting budget proportionally to normalized score when `multi_canvas=True` and budget >= 1600, or focusing top-1 under tight budgets) and stitch their compiled frames with a unified `CompilationReport`.
5. **Revision-keyed in-memory LRU cache**:
   - Compute a deterministic cache fingerprint from `(actor_scope_hash, canvas_id, working_rev, sorted_view_pin_ids, sorted_mounted_capsule_ids_and_latest_versions, query, token_budget, config_tuple, focused_ids, pinned_ids, exclude_ids, frontier_ids)`.
   - Store up to 64 compiled results in an `OrderedDict` LRU protected by a lock. Any Canvas edit bumps `working_rev`, and any view-pin or upstream Capsule publish changes the fingerprint, guaranteeing zero stale cache reads.

**Alternatives considered:**
- *SQLite-persisted compilation cache table*: Rejected because in-memory LRU keyed by `working_rev` avoids extra write lock contention on read-only `compile` calls and already eliminates redundant scoring across multi-turn agent loops.
- *Fixed rigid bucket caps without spillover*: Rejected because a Canvas with zero conflicts should let unused caveat floor flow to modules and evidence instead of wasting tokens.

### Decision 4: Lightweight Memory Lifecycle via `status="proposed"` (`engine/consolidation.py`)
- Reuse `working_nodes.status = 'proposed'` and `working_edges.status = 'proposed'` with `metadata.proposal_id` tagging each staged batch (no new SQLite tables required).
- `propose_memory(actor_id, canvas_id, items, ...)`:
  1. For each candidate `(kind, title, content, source_ref, attachments, intent)`, search active nodes on `canvas_id` via FTS5 + lexical Jaccard (plus optional cosine similarity when a local BGE embedder is loaded).
  2. Classify matches:
     - High similarity (`>= 0.72` lexical/semantic blend) & same `kind`: recommend `"update"` targeting `matched_node_id` (storing `metadata.target_node_id` and `metadata.recommended_action = "update"`).
     - Moderate-to-high overlap (`>= 0.45`) with explicit `intent == "supersede"` or polarity shift cues: recommend `"supersedes"` and stage a `proposed` `supersedes` edge from candidate → `matched_node_id`.
     - Otherwise: recommend `"create"`.
  3. Persist staged `proposed` nodes/edges inside a single transaction (without incrementing `working_rev` or with an explicit `memory.proposed` event so UI updates live). Actually, incrementing `working_rev` on stage/merge keeps optimistic concurrency uniform across all mutating endpoints.
- `review_proposal(actor_id, canvas_id, proposal_id, decision: "accept" | "reject", expected_rev)`:
  - `"accept"`: Inside one transaction, promote `"create"`/`"supersedes"` nodes & edges to `"active"`, apply `"update"` payload onto `target_node_id` (archiving the temporary proposed stub), run L1/L2 composition + epistemic lint, emit `memory.proposal_accepted`.
  - `"reject"`: Archive all `proposed` nodes/edges tagged with `proposal_id`, emit `memory.proposal_rejected`.
- `analyze_maintenance(actor_id, canvas_id)`: Pure zero-LLM scan returning `UNARCHIVED_SUPERSEDED`, `STALE_CODE_REF`, `MISSING_CODE_REF`, and `OUTDATED_CAPSULE_IMPORT` findings.

### Decision 5: Shared `WorkspaceApplicationService` & Transactional Event Outbox
1. **Transactional Event Outbox (`SQLiteStore`)**:
   - Track transaction depth (`_tx_depth`) and a `_pending_events: list[EventRecord]` buffer on `SQLiteStore` (guarded by `_lock`).
   - When `append_event()` is called while `_tx_depth > 0`, insert into `events` **using the active open transaction** (no nested `commit()`) and queue the `EventRecord` in `_pending_events`.
   - On outermost `transaction()` exit: commit SQLite first, then flush `_pending_events` to in-memory `EventSubscriber` callbacks; on exception/rollback, rollback SQLite and clear `_pending_events` so subscribers never observe rolled-back writes.
   - Move all `append_event(...)` calls in `CanvasEngine`, `CompositionEngine`, and `ConsolidationEngine` inside their mutating `with self._store.transaction():` blocks.
2. **WebSocket `since_seq` Resumption (`memcanvas_server/app.py` & `state.py`)**:
   - Accept optional `?since_seq=<int>` on `/ws/events`.
   - Upon accept, query `store.list_events(since_seq=since_seq, limit=500)` and send missed events before registering the socket for live hub broadcasts (deduplicating any event with `seq <= last_replayed_seq`).
3. **`WorkspaceApplicationService` (`packages/memcanvas-core/src/memcanvas/application/service.py`)**:
   - Expose cohesive high-level methods (`overview`, `compile_or_route`, `mutate_batch`, `pack_capsule`, `import_capsule`, `validate_composition`, `propose_memory`, `review_proposal`, `maintenance_report`, `sync_drift`) attached as `workspace.service` on `MemCanvasWorkspace`.
   - Refactor `memcanvas-server/app.py` endpoints and `memcanvas-mcp/server.py` tool handlers to delegate to `workspace.service` so both surfaces share identical validation, error mapping, and diagnostic payloads.
   - In MCP (`memcanvas-mcp/server.py`), make `canvas_id` optional in `memcanvas_compile` (triggers `route_and_compile` when omitted) and add `memcanvas_propose` (total = 10 lean tools).

### Decision 6: Desktop Workbench **Context Inspector** UI (`apps/desktop`)
- Add a third right-sidebar mode `"context"` (alongside `"auto"` Node Details and `"agent"` Copilot) toggled by a compact **Context Inspector** button in `TopBar.tsx` or `CanvasBottomDock.tsx` (preserving the minimalist cool-neutral aesthetic).
- Panel displays:
  1. Query input + Token Budget slider/preset pills (`1200` / `2400` / `4800` / `8000`) + "Compile" action + cache-hit pill.
  2. Segmented mineral horizontal progress bar showing per-bucket token usage (`Pinned`, `Caveats`, `Decisions/Modules`, `Capsules`, `Evidence/Artifacts`, `Relations/Hints`, `Free`).
  3. Cross-capsule L1/L2 composition findings banner (with opt-in "Run L3 Semantic Check" button when an LLM provider is configured).
  4. Filterable Included / Omitted / Expansion Hints list where clicking any item focuses the node on the canvas.
  5. Collapsible raw compiled Markdown prompt with one-click Copy.
- Canvas overlay: Store `activeCompileHighlight: { includedIds, omittedIds, hintCapsuleNodeIds } | null` in `useCanvasStore` (cleared when closing Context Inspector) to apply subtle visual rings/opacity (`data-compile-state="included|omitted|hint"`) without mutating persisted layout or node status.
- Surface `DIAMOND_VERSION_SKEW` and `CONSTRAINT_KEY_CONFLICT` in TopBar's existing compact Shield diagnostic popover (`TopBar.tsx`) and map their zh/en labels.

## Risks / Trade-offs

- **[Cache key drift]** → If a new mutable input (e.g., a newly published upstream Capsule version) isn't included in the compiler cache key, `compile` could return stale `STALE_CAPSULE_IMPORT` warnings. **Mitigation:** Include `(source_canvas_id, latest_capsule_version)` tuples for all mounted Capsules directly in the cache key and cover invalidation with dedicated unit tests.
- **[Strict `active`-only compile filtering breaks callers relying on `proposed` nodes]** → **Mitigation:** Add `include_proposed: bool = False` option on `ContextCompiler.compile` and audit all existing tests (`tests/`) to verify no existing fixture relies on compiling `proposed` nodes by default.
- **[In-transaction event writes increase transaction scope slightly]** → **Mitigation:** `INSERT INTO events` is a single indexed row write in SQLite WAL (< 0.1 ms), and subscriber callbacks still run *after* `COMMIT` so no slow I/O occurs while holding the SQLite write lock.
- **[L3 semantic review latency & cost]** → **Mitigation:** Keep L3 strictly opt-in behind an explicit endpoint/flag (`enable_semantic_review=False` by default), send only compact contract payloads, and enforce a short timeout + graceful fallback to L1/L2 findings on provider failure.
- **[Frontend state sprawl from Context Inspector]** → **Mitigation:** Keep compile preview state transient inside `useInspectorStore` / `useCanvasStore`, completely decoupled from node drafts and WebSocket canvas patches, and auto-stale-badge the preview when `working_rev` advances.

## Migration Plan

- **Zero-downtime SQLite compatibility**: No existing SQLite tables require destructive `ALTER TABLE` or migration scripts. Existing `capsules.contract_json` rows deserialize cleanly with empty defaults for `assumptions`, `constraints`, and `dependencies`.
- **Incremental phased rollout**:
  1. Land Phase 1 (`CapsuleContract` + `CompositionValidator` L1/L2/L3) and Phase 2 (`ContextCompiler` stratified allocation + `CompilationReport` + cache + `route_and_compile` + Workbench Context Inspector) first—both are purely additive.
  2. Land Phase 3 (`WorkspaceApplicationService`, transactional outbox, WebSocket `since_seq`, and `proposed` memory lifecycle) while keeping existing REST and MCP signatures backward-compatible.
  3. Land Phase 4 (optional `ModularMemory` ablation flag in research baselines + end-to-end verification).
- **Rollback**: Because storage schema and legacy API response shapes remain backward-compatible, rolling back any single phase requires only reverting the corresponding commit(s) with no database downgrade step.
