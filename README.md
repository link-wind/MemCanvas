<p align="center">
  <img src="docs/assets/github-banner.png" alt="MemCanvas — Auditable Contractual Memory & Spatial Workbench for Long-Horizon AI Agents" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/React-19-2563EB?style=flat-square&logo=react&logoColor=white" alt="React 19" />
  <img src="https://img.shields.io/badge/Tauri-v2-0F766E?style=flat-square&logo=tauri&logoColor=white" alt="Tauri v2" />
  <img src="https://img.shields.io/badge/MCP-JSON--RPC%202.0-6D28D9?style=flat-square" alt="MCP Protocol" />
  <img src="https://img.shields.io/badge/SQLite-WAL%20%2B%20FTS5-15803D?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite WAL + FTS5" />
</p>

# MemCanvas

**MemCanvas** is a local-first **Auditable Contractual Memory & Context Compilation Engine** for long-horizon AI Agents — shipped as a Python core engine, an async streaming FastAPI server, a standard **MCP (Model Context Protocol)** server, and a minimalist light-mode spatial workbench (**React 19 + Tailwind v4 + Zustand + React Flow + Tauri v2**).

> **Core problem solved:** Long-horizon coding and research agents silently lose caveats, refutations, and boundary conditions when compressing prior context into summaries or flat vector chunks. MemCanvas turns agent memory into **typed, versioned, lint-checked semantic graphs** with budgeted context compilation, on-demand capsule expansion, and targeted DAG impact invalidation.

---

## Workbench Preview

<p align="center">
  <img src="docs/assets/workbench-showcase.png" alt="MemCanvas Spatial Workbench — Mineral Index Cards, 4-Zone Blueprint Swimlanes, Versioned Capsules & Node Inspector" width="100%" />
</p>

<sub>Four-zone architectural blueprint canvas with mineral-coded index cards (<code>module</code>, <code>capsule</code>, <code>artifact</code>, <code>decision</code>, <code>evidence</code>, <code>claim</code>, <code>question</code>, <code>reference</code>), embedded HTML/UI artifact previews, versioned milestone timeline, compact contract diagnostics, and a streaming HITL Agent inspector.</sub>

---

## System Architecture

<p align="center">
  <img src="docs/assets/system-architecture.png" alt="MemCanvas v0.3 System Architecture — Four-Layer Local-First Engine across Clients, Dual Protocol Edge + WorkspaceApplicationService, Compositional Core (Composition L1/L2/L3, Stratified Compiler, Consolidation, Drift Sync), and SQLite WAL Transactional Outbox" width="100%" />
</p>

- **01 · Clients & Surfaces:** Interactive React 19 / Tauri v2 workbench (`apps/desktop`) with 4-zone blueprint swimlanes, live **Context Inspector** (`CompilationReport` token buckets + canvas highlight overlays), and 256-bit Bearer sidecar watchdog, alongside external MCP coding agents (`Claude Code`, `Cursor`, `Codex CLI`) with automatic per-repo workspace isolation.
- **02 · Protocol Edge & Unified Service:** Dual-surface boundary — `memcanvas-server` (FastAPI REST/SSE + resumable WS `since_seq` replay + HITL `RunManager`) and `memcanvas-mcp` (10 compact memory/proposal/sync primitives + `--profile slim` 5-tool mode + 3 resources) sharing one `WorkspaceApplicationService` facade for strict REST/MCP parity.
- **03 · `memcanvas-core` Engine:** `CanvasEngine` / `CompositionEngine` (`expected_rev` CAS, extended `CapsuleContract` with `assumptions`/`constraints`/`dependencies`, **3-Tier L1/L2/L3 `CompositionValidator`**, `trace_impact` DAG), **Auditable Stratified `ContextCompiler`** (protected caveat buckets, `CompilationReport`, LRU cache, `route_and_compile`), **`ConsolidationEngine`** (dedup/supersedes `proposed` staging + zero-LLM maintenance), lightweight `AsyncAgentRuntime`, and AST/hash drift sync + Hybrid RRF retrieval.
- **04 · Local-First Persistence & External Boundaries:** Single-file ACID SQLite WAL + FTS5 + **Transactional Event Outbox** (post-commit subscriber flush + replay) + `RunRepository` (`agent_runs` / `agent_spans` + OTLP/JSON export), atomic workspace files (`MEMORY.md`, `.mcp.json`, ZIP backups), and pluggable LLM endpoints.

---

## Key Engineering Highlights

| Capability | Implementation |
| :--- | :--- |
| **3-Tier Compositional Validation (L1/L2/L3)** | Extended `CapsuleContract` (`key_claims`, `assumptions`, `constraints`, `dependencies`, `open_questions`) paired with deterministic zero-LLM **L1** (transitive `DIAMOND_VERSION_SKEW`) and **L2** (`CONSTRAINT_KEY_CONFLICT`, `STALE_CAPSULE_IMPORT`, `UNSATISFIED_ASSUMPTION`) validators, plus opt-in narrow **L3** semantic contract review and mandatory `system_caveat_refs` rescue. |
| **Auditable Stratified Context Compiler** | Replaces flat greedy truncation with stratified token budgets (protected floors for pinned, caveat/conflict, and core decision/module strata), produces structured `CompilationReport` (per-bucket usage + per-node include/omit attribution), caches by `(working_rev, pins, capsule versions, query, budget)`, and supports 1-call scope-aware `route_and_compile`. |
| **Staged Memory Lifecycle (`ConsolidationEngine`)** | `propose_memory` stages `status="proposed"` nodes/edges with FTS5/lexical/BGE near-duplicate and supersession detection (`create` / `update` / `supersedes`), atomic CAS `review_proposal` (`accept`/`reject`), and zero-LLM `analyze_maintenance` diagnostics — exposed via REST and `memcanvas_propose`. |
| **Unified Service & Transactional Outbox** | `WorkspaceApplicationService` guarantees identical mutation, pack/import, compile, and proposal semantics across REST and MCP; `SQLiteStore` writes `EventRecord` inside mutating transactions and flushes subscribers strictly post-`COMMIT`, powering resumable `/ws/events?since_seq=` sync. |
| **Per-Repo Isolated Lean MCP (`full` / `slim`)** | `packages/memcanvas-mcp` (and `memcanvas-sidecar --mcp`) exposes 10 compact tools (`--profile slim` for 5 core tools) with 4-zone blueprint `zone` metadata support, compact JSON payloads, and 4-level automatic workspace resolution (`.memcanvas/` → bound `~/.memcanvas/*` → isolated `~/.memcanvas/<repo-slug>` → fallback) so multi-repo agents never cross-contaminate. |
| **Async Streaming Runtime + HITL & OTLP** | `AsyncAgentRuntime` streams token deltas over SSE (`httpx.AsyncClient`), schedules parallel read-only tool batches via `asyncio.gather`, pauses mutating tools for Human-in-the-Loop approval (`POST /api/agent/runs/{id}/approve`), and exports OpenTelemetry **OTLP/JSON** traces (`GET /api/agent/runs/{id}/otlp`). |
| **Minimalist Light Workbench & Context Inspector** | React 19 + Tailwind CSS v4 cool-neutral & mineral index-card design system ([DESIGN_SYSTEM.md](apps/desktop/DESIGN_SYSTEM.md)), 4-zone blueprint swimlanes, live **Context Inspector** (`included`/`omitted`/`hint` canvas overlays + segmented token-bucket bar), milestone replay, compact L1/L2/L3 diagnostics, Trace Impact ripple view, and Capsule diff. |
| **Rigorous Evaluation Harness** | Multi-backend evaluation suite (`SciCanvas-Bench`, `RealSciCanvas`, `LongMemEval`) with deterministic verifiers, `MemCanvasBackend(enable_contracts=...)` paired ablations, and SQLite atomic budget ledgers (`experiments/`). |

---

## Monorepo Layout

- [`packages/memcanvas-core`](packages/memcanvas-core) — Domain models (`CapsuleContract`, `CompilationReport`, `MemoryProposal`), SQLite WAL/FTS5 + Transactional Outbox + `RunRepository`, `WorkspaceApplicationService`, Canvas/Composition/Validation/Consolidation engines, Stratified `ContextCompiler`, `AsyncAgentRuntime`, `ProviderGateway`, and 7 `MemoryBackend` baselines.
- [`packages/memcanvas-server`](packages/memcanvas-server) — FastAPI local daemon & Tauri v2 sidecar (REST, SSE streaming, HITL/cancel controls, resumable WebSocket `since_seq` EventBus, Hybrid RRF corpus search, optional static Web UI hosting).
- [`packages/memcanvas-mcp`](packages/memcanvas-mcp) — Standalone MCP stdio server (`memcanvas-mcp` CLI) exposing compact MemCanvas tools (`full` / `slim`), auto-isolated per-repo workspaces, and resources.
- [`apps/desktop`](apps/desktop) — Minimalist light-mode Web & Tauri v2 workbench (`React 19`, `Tailwind v4`, `Zustand`, `@xyflow/react`, `elkjs`, `Vitest`).
- [`benchmarks/scicanvas`](benchmarks/scicanvas) & [`experiments`](experiments) — Multi-model evaluation benchmarks, verifiers, and sweep runners.
- [`docs/architecture.md`](docs/architecture.md) — Detailed v0.3 system & research design specification.

---

## Quick Start

### 1. One-Command Web Mode (Docker — Zero Local Setup)
```bash
docker compose up --build
```
Open **http://localhost:8765** — launches MemCanvas with pre-seeded demo canvases, capsules, live Contract Linter modal, Trace Impact ripple view, and the streaming Agent panel.

### 2. Local Single-Port Web Mode (Python + Built Frontend)
```bash
uv sync --all-packages
npm --prefix apps/desktop ci
npm --prefix apps/desktop run build
uv run memcanvas-server --dev --port 8765 --web-dist apps/desktop/dist
```
Open **http://127.0.0.1:8765**.

### 3. Local Dev Mode (Hot Reload)
```bash
# Terminal 1: FastAPI server with seeded demo
uv run memcanvas-server --dev --port 8765

# Terminal 2: Vite dev server (http://127.0.0.1:1420)
npm --prefix apps/desktop run dev
```

### 4. Native Tauri v2 Desktop App (Dev & Standalone `.app`/`.dmg` Release)
Automatically spawns `memcanvas-server` on an ephemeral localhost port with a 256-bit Bearer token and stdin/PID orphan watchdog:
```bash
# Development mode (hot reload)
npm --prefix apps/desktop run tauri -- dev

# Standalone macOS .app/.dmg bundle (build on the target Mac architecture)
uv run --with pyinstaller python scripts/build_sidecar.py --onedir --smoke-test
npm --prefix apps/desktop run tauri -- build --config src-tauri/tauri.sidecar.macos.conf.json --bundles app,dmg
codesign --verify --deep --strict apps/desktop/src-tauri/target/release/bundle/macos/MemCanvas.app
```

The macOS bundle installs the engine at `Contents/MacOS/memcanvas-sidecar` and separates Python code in `Contents/Frameworks` from data in `Contents/Resources`. The default macOS configuration uses a local ad hoc signature and does not notarize the app. This layout avoids unpacking Python on each desktop or MCP launch. Keep the two build commands paired. Windows installers continue to use the target-suffixed single-file sidecar and `tauri.sidecar.conf.json`.

---

## Connect MemCanvas via MCP (Claude Code / Cursor / Codex)

Add MemCanvas to your MCP client configuration (omit `--workspace` to let MemCanvas **automatically isolate each Git repo** into its own workspace without touching `default_workspace`):

```json
{
  "mcpServers": {
    "memcanvas": {
      "command": "/absolute/path/to/MemCanvas/.venv/bin/memcanvas-mcp",
      "args": []
    }
  }
}
```

- **Automatic Per-Repo Workspace Resolution:** `1)` co-located `<repo>/.memcanvas/` → `2)` existing `~/.memcanvas/*` bound to the repo via `workspace.json` → `3)` deterministic isolated `~/.memcanvas/<repo-slug>` (auto-bound on first launch) → `4)` fallback `~/.memcanvas/default_workspace` for non-Git folders.
- **Minimal-Token Profile:** Pass `"args": ["--profile", "slim"]` (or `MEMCANVAS_MCP_PROFILE=slim`) to expose only the 5 core daily tools (`compile`, `mutate`, `expand`, `sync_drift`, `overview`), cutting tool-schema prompt overhead by ~60%.

**Exposed MCP Tools (10 compact memory, composition, lifecycle & drift-sync primitives — zero overlap with host search/file tools):**
`memcanvas_overview`, `memcanvas_compile` (1-call workspace routing when `canvas_id` is omitted), `memcanvas_mutate` (with 4-zone blueprint `zone` & `extension_point` support), `memcanvas_pack`, `memcanvas_expand`, `memcanvas_trace_impact`, `memcanvas_memory`, `memcanvas_sync_drift`, `memcanvas_init_repo`, `memcanvas_propose`.  
**Exposed MCP Resources:** `memcanvas://workspace/summary`, `memcanvas://workspace/memory`, `memcanvas://canvas/{canvas_id}/context` (plus one context URI per active canvas).  
Packaged desktop builds also expose the same stdio MCP server directly via `memcanvas-sidecar --mcp` (written automatically to `.mcp.json`).  
Ready-to-use plugin templates: [`packages/memcanvas-mcp/plugin-templates/mcp.json`](packages/memcanvas-mcp/plugin-templates/mcp.json) and [`SKILL.md`](packages/memcanvas-mcp/plugin-templates/SKILL.md).

---

## Testing & Verification

```bash
# Install the TypeScript compiler used by the architecture tests
npm --prefix apps/desktop ci

# Product tests, including architecture checks
uv run ruff check packages tests scripts
uv run --frozen --no-group research pytest -m "not research" -v

# Optional comparison backends and offline research tests
uv run --frozen --group research pytest -m research -v

# Frontend typecheck, production bundle, Vitest suite, and Playwright browser E2E
npm --prefix apps/desktop run build
uv run python scripts/ratchets/run_all.py --require-dist
npm --prefix apps/desktop test
npm --prefix apps/desktop run test:e2e

# Native Tauri Rust shell tests
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml
```
