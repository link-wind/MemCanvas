# MemCanvas Architecture & Research Design Specification (v0.3)

> Status: Active Implementation · v0.3 Compositional Memory Engine  
> Target Positioning: *MemCanvas: Contract-Based Compositional Memory for Long-Horizon Agents*  
> Surfaces: Tauri v2 + React 19 Spatial Workbench · FastAPI Local Sidecar · Lean MCP (`memcanvas-mcp`)

## 1. Vision & Four-Layer Memory Abstraction

**MemCanvas** is a local-first, **contract-based compositional memory engine** for long-horizon AI Agents, rather than a generic canvas editor with an attached agent. It cleanly separates four distinct lifecycles:

| Layer | Role | Lifecycle & Persistence |
| :--- | :--- | :--- |
| **Workspace** | Project boundary, scope grants, bound repository, durable `MEMORY.md`, and run telemetry | Per-project isolated local directory (`<repo>/.memcanvas/` or `~/.memcanvas/<repo-slug>/`) |
| **Canvas** | Editable working-memory semantic graph organized into 4-zone architectural blueprints (`entry` / `core` / `external` / `crosscutting`) | Mutable working tree (`working_nodes`, `working_edges`) with optimistic concurrency (`expected_rev`) |
| **Capsule** | Reusable, versioned semantic module with an immutable snapshot and explicit interface contract (`CapsuleContract`) | Content-frozen snapshots (`snapshots`, `capsules`) composed across canvases as an acyclic DAG |
| **Context** | Task-specific, budget-stratified model input dynamically compiled from one or more canvases with full inclusion/omission audit trails | Ephemeral runtime artifact (`CompiledContext` + `CompilationReport`) cached by semantic revision |

Transient Agent execution state stays strictly inside `AsyncAgentRuntime` / `RunRepository`; only durable decisions, verified artifacts, and staged memory proposals enter the Canvas/Capsule memory layers.

---

## 2. Core Research Hypothesis & Fair Comparison Strategy

**Primary Research Question:**
> Under fixed context token budgets, does **compositional memory with explicit semantic contracts, deterministic multi-tier validation, and lazy dependency-aware compilation** reduce critical caveat loss, cross-module constraint violations, and negative transfer in long-horizon agent tasks compared to flat, filesystem, RAG, and contract-free modular baselines?

| Dimension | Mechanism Evaluated | Primary Metrics |
| :--- | :--- | :--- |
| **Core (Compositional Contracts)** | `CapsuleContract` (`key_claims`, `assumptions`, `constraints`, `dependencies`, `open_questions`) + L1/L2/L3 validation + `detail_index` lazy expansion | Task correctness, cross-module constraint satisfaction, missed caveat rate, negative transfer rate, token efficiency |
| **Structure & Update Propagation** | Typed edges (`supports`, `contradicts`, `qualifies`, `depends_on`, `supersedes`, `implements`) + DAG `trace_impact` + code drift sync | Refutation propagation accuracy, dormant-subgraph preservation ratio, citation F1 |
| **Human-Agent Co-Editing (Separate Study)** | 4-zone blueprint spatial organization + live `Context Inspector` + HITL proposal staging | Evaluated separately from pure memory-algorithm ablations to avoid confounding UI vs. representation gains |

### Unified Fair Comparison (`MemoryBackend` Protocol)
All baselines share the same `AgentRuntime`, `ProviderGateway`, `SearchIndex` (SQLite FTS5 BM25 + optional BGE vectors), `CostTracker`, and `EvaluationHarness`:
1. **`FullContext` / `SummaryBackend`**: Rolling summary / full-history baseline.
2. **`FilesystemBackend`**: Topic directories + Markdown notes + `list/read/write/search`.
3. **`VectorRAG` / `FlatGraphBackend`**: Flat vector/graph retrieval without capsule encapsulation.
4. **`ModularGraphBackend` & `MemCanvasBackend(enable_contracts=False)`**: Controlled ablation with identical modular snapshots/routing but without explicit contract linting, caveat rescue, or L1/L2 conflict checks.
5. **`MemCanvasBackend(enable_contracts=True)`**: Full contractual compositional memory with stratified compilation and lazy expansion.

---

## 3. System Architecture ("One Transactional Core, Dual Protocol Edge")

```text
┌────────────────────────────────────────────────────────────────────────────────────────┐
│  01 · Clients & Agent Surfaces                                                         │
│  • apps/desktop (React 19 + Tailwind v4 + React Flow/ELK + Context Inspector)          │
│  • Tauri v2 Thin Rust Shell (Sidecar Watchdog, 256-bit Bearer Token, OS Keychain)      │
│  • External Coding Agents (Claude Code / Codex / Cursor via per-repo isolated MCP)     │
└───────────────────────────────┬───────────────────────────────────┬────────────────────┘
                                │ REST · SSE · WS (?since_seq=)     │ JSON-RPC 2.0 (stdio)
┌───────────────────────────────▼───────────────────────────────────▼────────────────────┐
│  02 · Protocol Edge & Unified Application Service                                      │
│  • packages/memcanvas-server (FastAPI Daemon, RunManager HITL/SSE, WS Replay)          │
│  • packages/memcanvas-mcp (10 compact tools, --profile slim 5-tool mode, 3 resources)  │
│  • WorkspaceApplicationService (memcanvas/application/service.py — REST/MCP parity)    │
└───────────────────────────────────────────────┬────────────────────────────────────────┘
                                                │ In-process calls (ACID transactions)
┌───────────────────────────────────────────────▼────────────────────────────────────────┐
│  03 · packages/memcanvas-core (Pure Python Memory Engine — Zero Web/UI Dependencies)   │
│  • CanvasEngine & CompositionEngine (CAS expected_rev, Capsules, DAG trace_impact)     │
│  • CompositionValidator (Zero-LLM L1 diamond skew, L2 constraint conflict, opt-in L3)  │
│  • Stratified ContextCompiler (Budget buckets, CompilationReport, LRU cache, routing)  │
│  • ConsolidationEngine (Staged proposed memory, dedup/supersedes, zero-LLM maintenance)│
│  • Repo Drift Sync (AST symbol graph + SHA-256 code_ref) & lightweight AsyncRuntime    │
└───────────────────────────────────────────────┬────────────────────────────────────────┘
                                                │ Single-file ACID SQLite WAL + Atomic FS
┌───────────────────────────────────────────────▼────────────────────────────────────────┐
│  04 · Local-First Persistence & External Boundaries                                    │
│  • SQLite WAL + FTS5 + Transactional Event Outbox (post-COMMIT flush + seq replay)     │
│  • RunRepository (agent_runs, agent_spans, OTLP/JSON export) & BGE vector cache        │
│  • Atomic workspace files (workspace.json, MEMORY.md, .mcp.json, ZIP backups) + LLMs   │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

### Tauri v2 ↔ Python Sidecar Contract
- **Zero-Hardcoded-Port Handshake:** Rust generates a 256-bit `MEMCANVAS_AUTH_TOKEN` (env var, never CLI args) and spawns `memcanvas-sidecar --port 0 --parent-pid <pid>`. Sidecar binds `127.0.0.1:0` and emits `{"event": "ready", "port": <port>, "protocol": 1}` on stdout.
- **Orphan Process Watchdog:** Monitors `stdin` EOF plus periodic `parent_pid` checks to guarantee clean SQLite WAL checkpoints with zero zombie processes.
- **Standalone MCP Binary:** The exact same bundled sidecar exposes stdio MCP via `memcanvas-sidecar --mcp`.

---

## 4. Core Engine Mechanisms (v0.3)

### 4.1 Semantic vs. View State Isolation & 4-Zone Blueprints
2D canvas coordinates (`x, y, width, height, collapsed, pinned_by_user`) live strictly in `canvas_view_state`:
- Human drag/zoom changes never bump `canvas.working_rev` or pollute experiment snapshots.
- Semantic nodes carry optional architectural blueprint metadata (`metadata.zone ∈ {"entry", "core", "external", "crosscutting"}` and `metadata.extension_point`) readable/writable across Desktop UI, REST, and MCP (`memcanvas_mutate`, `memcanvas_init_repo`), enabling deterministic 4-zone swimlane layouts without hardcoding pixel coordinates.

### 4.2 Unified Addressing, Node Kinds & Edge Relations
- **NodeRef URIs:** `{canvas_id}@v{version}:{node_id}` (immutable snapshot) and `{canvas_id}@HEAD:{node_id}` (working tree).
- **Node kinds:** `module`, `capsule`, `artifact`, `decision`, `evidence`, `claim`, `question`, `reference`.
- **Node lifecycle status:** `active`, `proposed` (staged by `ConsolidationEngine`, excluded from default context compilation until accepted), `archived`.
- **Edge relations:** `depends_on`, `implements`, `references`, `supports`, `qualifies`, `contradicts`, `supersedes`, `cites`.

### 4.3 Extended `CapsuleContract` & 3-Tier `CompositionValidator`
When packing or composing Capsules, `CapsuleContract` captures:
- `purpose`, `exported_node_ids`, `key_claims`, `caveats_and_assumptions`
- Typed `assumptions` (`ContractAssumption`: `statement`, `scope`, `source_node_ids`)
- Typed `constraints` (`ContractConstraint`: `key`, `value`, `scope`, `severity`, `source_node_ids`)
- Auto-populated `dependencies` (`CapsuleDependency`) from nested imported Capsules, plus `open_questions`.

Validation runs in three explicit tiers:
- **L1 — Structural Validator (Zero-LLM, always-on):** Referential integrity, DAG acyclicity, and transitive `DIAMOND_VERSION_SKEW` detection across nested Capsule dependencies.
- **L2 — Constraint Validator (Zero-LLM, always-on):** Detects cross-capsule `CONSTRAINT_KEY_CONFLICT`, `STALE_CAPSULE_IMPORT`, `UNSATISFIED_ASSUMPTION`, and undisclosed `contradicts`/`qualifies`/`supersedes` edges (with mandatory `system_caveat_refs` rescue).
- **L3 — Semantic Reviewer (Opt-in LLM):** Compares only compact contract surfaces via `ProviderGateway` when explicitly triggered on critical pack/composition boundaries, with graceful fallback.

### 4.4 Auditable Stratified `ContextCompiler` & Workspace Routing
`ContextCompiler` serves as the primary runtime entry point to memory:
1. **Scope-Aware Routing (`route_and_compile`):** When `canvas_id` is omitted, ranks accessible Canvases via FTS5/lexical/BGE relevance and allocates budget across top Canvases in one call.
2. **Stratified Token Budgeting:** Reserves protected floors for pinned nodes, active caveats/conflicts, and core decisions/modules before filling remaining evidence/detail — preventing silent caveat truncation under tight budgets.
3. **Structured `CompilationReport`:** Records per-bucket token usage, per-node `included`/`omitted` attribution with scores, active L1/L2 composition findings, and `cache_hit` status — rendered live in Desktop's **Context Inspector** with canvas highlight overlays (`included` / `omitted` / `hint`).
4. **Revision-Keyed LRU Cache:** Keyed by `(working_rev, pinned_ids, mounted capsule versions, query, budget, options)` and invalidated automatically on mutation or capsule upgrade.

### 4.5 Staged Memory Lifecycle (`ConsolidationEngine`)
- **`propose_memory`:** Stages candidate nodes/edges with `status="proposed"` and runs FTS5/lexical/BGE similarity checks against active memory to classify each item as `create`, `update`, or `supersedes`.
- **`review_proposal`:** Atomically accepts (promoting to `active` and wiring `supersedes` edges) or rejects proposals under `expected_rev` CAS.
- **`analyze_maintenance`:** Zero-LLM health report flagging stale `code_ref` fingerprints, outdated Capsule imports, orphaned/duplicate nodes, and long-pending proposals.

### 4.6 Unified Service, Transactional Outbox & Multi-Repo MCP Isolation
- **`WorkspaceApplicationService`:** Single domain orchestration facade shared by FastAPI (`memcanvas-server`) and MCP (`memcanvas-mcp`), eliminating REST/MCP behavioral drift.
- **Transactional Event Outbox:** `SQLiteStore` inserts `EventRecord` rows inside mutating `transaction()` blocks and flushes in-process subscribers strictly after outermost `COMMIT` (dropping queued notifications on `ROLLBACK`). WebSocket clients resume missed events via `/ws/events?since_seq=<last_seq>`.
- **Per-Repo Automatic MCP Isolation:** `memcanvas-mcp` resolves workspaces in order: `<repo>/.memcanvas/` → bound `~/.memcanvas/*` (`workspace.json` `repo.root`) → deterministic `~/.memcanvas/<repo-slug>` (auto-bound on launch) → fallback `~/.memcanvas/default_workspace`. Supports `--profile full` (10 compact tools) and `--profile slim` (5 core tools).

---

## 5. SQLite Schema Overview (Local Workspace)

A local workspace is a portable directory (`workspace.json`, `memcanvas.db`, `corpus/`, `artifacts/`, `MEMORY.md`). Key SQLite tables (WAL mode + `PRAGMA foreign_keys = ON`):

- **Working Tree:** `canvases`, `working_nodes`, `working_edges`
- **Immutable Snapshots & Composition:** `snapshots`, `snapshot_nodes`, `snapshot_edges`, `capsules`, `capsule_imports`
- **Corpus & Retrieval:** `documents`, `doc_chunks`, `fts_nodes` (FTS5), `fts_chunks` (FTS5), cached BGE embeddings
- **Governance, Outbox & Telemetry:** `scope_grants`, `events` (transactional outbox with monotonic `seq`), `agent_runs`, `agent_spans`
- **UI Layout Isolation:** `canvas_view_state`
