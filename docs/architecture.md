# MemCanvas Architecture & Research Design Specification (v0.2)

> Status: Active Implementation · Phase 1 (Core Engine & Research Prototype)  
> Target Venues: ACL / IJCAI / ICML 2027 · Desktop Client: Tauri v2 + React Flow

## 1. Vision & Positioning

**MemCanvas** is an Agent-native, local-first **contractual compositional memory system** and interactive research canvas. A Canvas simultaneously serves as an editable knowledge document, persistent task state, and a composable memory module.

- **Research Core**: Investigate whether *recursive modular memory with explicit interface contracts, immutable snapshots, and lazy dependency-aware context compilation* outperforms flat, filesystem, and standard graph baselines on long-horizon scientific literature synthesis, cross-topic composition, and multi-agent collaboration under fixed token budgets.
- **Product Core**: A local-first desktop research IDE (**Tauri v2 + React Flow + Python Sidecar**) where humans and agents co-edit structured knowledge canvases, inspect evidence provenance back to original PDFs/papers, and compose historical project capsules via drag-and-drop.

---

## 2. Core Research Questions & Evaluation Strategy

| RQ | Core Hypothesis | Primary Metrics |
|---|---|---|
| **RQ1 (Structure)** | Explicit typed relations (`supports`, `contradicts`, `qualifies`, `supersedes`) + multi-granularity access outperform linear/flat memory on evolving scientific corpora | Factual accuracy, refutation update rate, citation F1, total tokens |
| **RQ2 (Composition — Core)** | Agent-authored `CapsuleContract` + deterministic structural linting + hidden detail indexing + lazy recursive expansion reduces negative transfer and improves cross-topic constraint satisfaction over flat summaries or naive modular graphs | Cross-module constraint satisfaction, hidden conflict detection, negative transfer rate, missed expansion rate, total cost |
| **RQ3 (Collaboration)** | Module-scoped workspaces + explicit capsule contracts + impact tracing reduce cross-agent interference and communication overhead under coupled refutation/change propagation | Cross-module consistency, communication tokens, localized revision precision |

### Unified Fair Comparison (`MemoryBackend` Protocol)
All methods run on the exact same `AgentRuntime`, `LLMProvider`, `SearchIndex` (SQLite FTS5 BM25 + optional embeddings), `CostTracker`, and `EvaluationHarness`:
1. **`FilesystemBackend`**: Topic directories + Markdown notes + agent-maintained `README.md` + `list/read/write/search`.
2. **`FlatGraphBackend`**: Single global property graph with typed edges, FTS/vector search, and neighbor traversal (no capsule encapsulation or scope isolation).
3. **`ModularGraphBackend`**: Controlled ablation of MemCanvas — subgraph packing with plain text summary and standard retrieval, disabling structured contract linting, `detail_index` expansion hints, and conflict-aware expansion.
4. **`MemCanvasBackend`**: Full contractual compositional memory (with ablation flags: `no_edges`, `no_lint`, `no_hints`, `no_lazy_expand`, `no_scope`).

### Two-Tier Scientific Benchmark
1. **`SciCanvas-Bench` (Contamination-Proof Synthetic Scientific Microworld)**: Programmatically verifiable synthetic paper corpora with fictional methods/datasets (preventing LLM pretraining memorization), injected hidden caveats (`qualifies`), refutations (`contradicts`), and cross-topic constraints.
2. **Real arXiv Case Study**: Curated real arXiv paper clusters evaluated with blinded rubrics and human spot-checks to verify generalization.

---

## 3. System Architecture ("One Core, Two Modes")

```text
┌────────────────────────────────────────────────────────────────────────────┐
│  apps/desktop  (Tauri v2 Desktop Shell + React/TS Frontend)                │
│  • React Flow + elkjs (Canvas) · TipTap + KaTeX · PDF.js · Inspector       │
│  • Thin Rust Shell (~200 LOC): Window, Sidecar lifecycle, OS Keychain      │
└───────────────────────────────┬────────────────────────────────────────────┘
                                │ 127.0.0.1:<ephemeral_port>
                                │ REST (Bearer Token) + WebSocket (EventBus)
┌───────────────────────────────▼────────────────────────────────────────────┐
│  packages/memcanvas-server  (Python FastAPI Local Sidecar)                 │
│  • Auth Token · Workspace Manager · PDF/arXiv Ingestion · Event Stream     │
└───────────────────────────────┬────────────────────────────────────────────┘
                                │ In-process Python calls (Headless CLI too)
┌───────────────────────────────▼────────────────────────────────────────────┐
│  packages/memcanvas-core  (Pure Python Library — Zero Web/UI Dependencies) │
│  • Domain Models · SQLite WAL Storage · CanvasEngine · CompositionEngine   │
│  • ContextCompiler · ScopeManager · MemoryBackend Protocol · CostTracker   │
└────────────────────────────────────────────────────────────────────────────┘
```

### Tauri v2 ↔ Python Sidecar Contract
- **Zero-Hardcoded-Port Handshake**: Rust generates a 256-bit `MEMCANVAS_AUTH_TOKEN` (passed via env var, never CLI args) and spawns the Python sidecar with `--port 0 --parent-pid <pid>`. Sidecar binds `127.0.0.1:0` and emits a single JSON ready line on stdout: `{"event": "ready", "port": <port>, "protocol": 1}`.
- **Orphan Process Watchdog**: Sidecar monitors `stdin` EOF pipe closure (instant wakeup even on parent `SIGKILL`) plus periodic `parent_pid` checks, ensuring clean SQLite WAL checkpoint and zero zombie processes.
- **Platform Bridge Abstraction**: Frontend isolates native capabilities (`getServerConnection`, `pickWorkspaceFolder`, `getSecret`, `setSecret`) behind `src/platform/bridge.ts` with `tauriAdapter.ts` and `webAdapter.ts`, enabling fast browser-only development and research trace visualization.

---

## 4. Domain Representation & Storage Design

### 4.1 Semantic vs. View State Isolation
2D canvas coordinates (`x, y, width, height, collapsed, pinned_by_user`) are strictly stored in a separate `canvas_view_state` table:
- Semantic nodes, edges, and snapshots contain **zero** layout metadata.
- Human drag/zoom layout updates do **not** increment `canvas.working_rev` or pollute experiment snapshots.
- Agent-inserted nodes default to `pinned_by_user = false` and are incrementally placed by `elkjs` without moving user-pinned cards.

### 4.2 Unified Node Addressing (`NodeRef`)
Cross-canvas provenance and version-pinned edges use an explicit, human/LLM-readable URI:
- Immutable snapshot reference: `{canvas_id}@v{version}:{node_id}` (e.g., `lit_graph@v2:n_14`)
- Intra-canvas working reference: `{canvas_id}@HEAD:{node_id}`

### 4.3 Node Kinds & Edge Relations
- **Node kinds**: `evidence`, `claim`, `decision`, `question`, `capsule`
- **Node status**: `active`, `proposed` (for human-in-the-loop review), `archived`
- **Edge relations**: `supports`, `contradicts`, `qualifies`, `depends_on`, `supersedes`, `cites`

### 4.4 Agent-Authored Capsule Packing + Deterministic Linting
When an Agent calls `pack_canvas(canvas_id, contract, expected_rev)`:
1. Optimistic concurrency check (`expected_rev == canvas.working_rev`).
2. Freeze an immutable snapshot `(canvas_id, next_version)` in `snapshots`, `snapshot_nodes`, `snapshot_edges`.
3. Validate the Agent-authored `CapsuleContract`:
   - Every referenced `node_id` in `key_claims`, `caveats_and_assumptions`, `exported_node_ids` must exist in the snapshot.
4. Run **Deterministic Structural Linting** (zero LLM cost):
   - Detect any `contradicts` or `qualifies` edges in the snapshot whose endpoints are omitted from the Agent's contract, attaching structured `LintWarning` records and `system_caveat_refs`.
5. Deterministically build `detail_index` (inverted keyword/topic map over non-exported or detail-rich internal nodes) to power downstream **Expansion Hints** and mitigate unknown-unknown missed expansions.

### 4.5 Core Invariants
1. **Referential Integrity**: All capsule imports point to existing immutable `(source_canvas_id, source_version)` snapshots; deleting referenced snapshots is rejected.
2. **Acyclic Containment**: `capsule_imports` forms a strict DAG; cycles are rejected before commit.
3. **Bounded Recursive Expansion**: `expand_capsule` tracks `visited` sets, enforces `max_depth` and `token_budget`, prioritizes `contradicts`/`qualifies` neighbors alongside relevance, and explicitly reports omitted nodes/dependencies.
4. **Optimistic Concurrency**: Every write validates `expected_rev`; conflicts fail explicitly with current revision details.
5. **Service-Layer Scope Enforcement**: Read/write permissions are enforced inside `ScopeManager` before storage access, never left to prompt compliance.
6. **Full Cost Accounting**: Every read, write, pack, search, expansion, and retry logs token usage into the append-only `events` table.

---

## 5. SQLite Schema Overview (Local Workspace)

A local workspace is a portable directory (`workspace.json`, `memcanvas.db`, `corpus/`, `artifacts/`). Key SQLite tables (WAL mode + `PRAGMA foreign_keys = ON`):

- **Working Tree**: `canvases`, `working_nodes`, `working_edges`
- **Immutable Snapshots**: `snapshots`, `snapshot_nodes`, `snapshot_edges`
- **Composition**: `capsules`, `capsule_imports`
- **Corpus & Search**: `documents`, `doc_chunks`, `fts_nodes` (FTS5), `fts_chunks` (FTS5)
- **Governance & Telemetry**: `scope_grants`, `runs`, `events`
- **UI Layout Isolation**: `canvas_view_state`

---

## 6. Staged Implementation Roadmap

- **Phase 1 (Current)**: Monorepo scaffold + `memcanvas-core` (Domain, SQLite WAL + FTS5 storage, Canvas/Composition/Scope engines, Context Compiler, unified `MemoryBackend` + core backends) + invariant test suite + 3 hand-crafted scientific composition tasks.
- **Phase 2**: `memcanvas-server` (FastAPI + WebSocket EventBus + PDF/arXiv ingestion) + React Flow Web Inspector (running in browser via `webAdapter.ts`) for live trace visualization and debugging.
- **Phase 3**: `SciCanvas-Bench` parameterized generator, multi-agent refutation propagation experiments (RQ3), real arXiv case study, ablations, and statistical analysis.
- **Phase 4**: Tauri v2 desktop packaging (`src-tauri` Sidecar lifecycle, OS Keychain, native dialogs, full human-agent co-editing, PDF provenance viewer).
