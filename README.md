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
  <img src="docs/assets/system-architecture.png" alt="MemCanvas System Architecture — Dual-Surface Local-First Engine across Clients, Protocol Edge, memcanvas-core, and SQLite WAL Persistence" width="100%" />
</p>

- **01 · Clients & Surfaces:** Interactive React 19 / Tauri v2 workbench (`apps/desktop`) with 256-bit Bearer sidecar watchdog alongside external MCP coding agents (`Claude Code`, `Cursor`, `Codex CLI`).
- **02 · Protocol Edge:** Dual-surface boundary — `memcanvas-server` (FastAPI REST/SSE/WS + HITL `RunManager` + repo toolset) and `memcanvas-mcp` (9 orthogonal memory/sync tools + 3 resources) operating over the same local workspace.
- **03 · `memcanvas-core` Engine:** `AsyncAgentRuntime` (streaming SSE + parallel read-only tools), `CanvasEngine` / `CompositionEngine` (`expected_rev` CAS, versioned capsules, `trace_impact` DAG), deterministic zero-LLM `ContextCompiler` & Contract Linter, and AST/hash code drift sync + Hybrid RRF retrieval.
- **04 · Local-First Persistence & External Boundaries:** Single-file ACID SQLite WAL + FTS5 + `RunRepository` (`agent_runs` / `agent_spans` + OTLP/JSON export), atomic workspace files (`MEMORY.md`, `.mcp.json`, ZIP backups), and pluggable LLM endpoints.

---

## Key Engineering Highlights

| Capability | Implementation |
| :--- | :--- |
| **Compile-Time Contract Linter** | Deterministic zero-LLM graph audit on `pack_canvas` detects undisclosed `contradicts`, `qualifies`, and `supersedes` edges and injects mandatory `system_caveat_refs` pointers into versioned Capsules. |
| **Async Streaming Runtime + HITL** | `AsyncAgentRuntime` streams token deltas over SSE (`httpx.AsyncClient`), schedules parallel read-only tool batches via `asyncio.gather` with timeouts, supports cooperative cancellation, and pauses mutating tools for Human-in-the-Loop approval (`POST /api/agent/runs/{id}/approve`). |
| **Observability & OTLP Export** | Every run persists step/tool/compile/HITL spans in SQLite (`agent_runs`, `agent_spans`) and exports standard **OpenTelemetry OTLP/JSON** traces (`GET /api/agent/runs/{id}/otlp`) for Langfuse, Phoenix, or Jaeger. |
| **Dual-Surface Tool Architecture** | **Plugin surface** (`packages/memcanvas-mcp` — also bundled via `memcanvas-sidecar --mcp`) exposes 9 lean memory, drift-sync, and repo-init primitives so Claude Code / Codex reuse their own search/file tools; **Standalone desktop/web surface** adds repo inspection (`list_repo_files`, `read_repo_file`, `search_repo_code`) and lightweight web/GitHub lookup over the same shared SQLite WAL workspace. |
| **Targeted DAG Invalidation** | `trace_impact` computes minimal downstream affected nodes & dependent canvases so refuting one claim only wakes impacted subgraphs while unrelated memory stays dormant. |
| **Hybrid Retrieval & Isolation** | SQLite WAL + FTS5 full-text search fused with cached local BGE dense embeddings (RRF) on `/api/corpus/search`, optimistic concurrency (`expected_rev` → HTTP `409`), and thread-safe transactions. |
| **Minimalist Light Workbench** | React 19 + Tailwind CSS v4 cool-neutral & mineral index-card design system ([DESIGN_SYSTEM.md](apps/desktop/DESIGN_SYSTEM.md)), 4-zone blueprint swimlanes, Zustand stores, resilient incremental WebSocket sync, versioned milestone timeline replay, compact Contract Linter diagnostics, Trace Impact ripple view, and Capsule version diff. |
| **Rigorous Evaluation Harness** | Multi-backend evaluation suite (`SciCanvas-Bench`, `RealSciCanvas`, `LongMemEval`) with deterministic verifiers, paired ablations, and SQLite atomic budget ledgers (`experiments/`). |

---

## Monorepo Layout

- [`packages/memcanvas-core`](packages/memcanvas-core) — Storage (SQLite WAL/FTS5 + `RunRepository`), Canvas & Composition engines, Context Compiler, sync/async Agent Runtimes, `ProviderGateway`, and 7 `MemoryBackend` baselines.
- [`packages/memcanvas-server`](packages/memcanvas-server) — FastAPI local daemon & Tauri v2 sidecar (REST, SSE streaming, HITL/cancel controls, WebSocket EventBus, Hybrid RRF corpus search, optional static Web UI hosting).
- [`packages/memcanvas-mcp`](packages/memcanvas-mcp) — Standalone MCP stdio server (`memcanvas-mcp` CLI) exposing MemCanvas tools & resources.
- [`apps/desktop`](apps/desktop) — Minimalist white Web & Tauri v2 workbench (`React 19`, `Tailwind v4`, `Zustand`, `@xyflow/react`, `elkjs`, `Vitest`).
- [`benchmarks/scicanvas`](benchmarks/scicanvas) & [`experiments`](experiments) — Multi-model evaluation benchmarks, verifiers, and sweep runners.
- [`docs/architecture.md`](docs/architecture.md) — Detailed system specification.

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

# Standalone macOS .app/.dmg bundle (zero .venv/uv runtime dependency)
uv run --with pyinstaller python scripts/build_sidecar.py --tauri-triple aarch64-apple-darwin --smoke-test
npm --prefix apps/desktop run tauri -- build --config src-tauri/tauri.sidecar.conf.json
```

---

## Connect MemCanvas via MCP (Claude Code / Cursor / Codex)

Add MemCanvas to your MCP client configuration:

```json
{
  "mcpServers": {
    "memcanvas": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/absolute/path/to/MemCanvas",
        "memcanvas-mcp",
        "--workspace",
        "~/.memcanvas/default_workspace"
      ]
    }
  }
}
```

**Exposed MCP Tools (9 orthogonal cognitive memory, repo-init & drift-sync primitives — zero overlap with host search/file tools):**
`memcanvas_overview`, `memcanvas_compile`, `memcanvas_mutate`, `memcanvas_pack`, `memcanvas_expand`, `memcanvas_trace_impact`, `memcanvas_memory`, `memcanvas_sync_drift`, `memcanvas_init_repo`.  
**Exposed MCP Resources:** `memcanvas://workspace/summary`, `memcanvas://workspace/memory`, `memcanvas://canvas/{canvas_id}/context` (plus one context URI per active canvas).  
Packaged desktop builds also expose the same stdio MCP server directly via `memcanvas-sidecar --mcp --workspace <path>` (written automatically to `.mcp.json`).  
Ready-to-use plugin templates: [`packages/memcanvas-mcp/plugin-templates/mcp.json`](packages/memcanvas-mcp/plugin-templates/mcp.json) and [`SKILL.md`](packages/memcanvas-mcp/plugin-templates/SKILL.md).

---

## Testing & Verification

```bash
# Backend unit, streaming SSE, HITL, OTLP, coding orchestrator, and full-stack journey tests
uv run ruff check packages tests scripts
uv run pytest -v

# Include the optional research suites
uv run --group research pytest -v

# Frontend typecheck, production bundle, Vitest suite, and Playwright browser E2E
npm --prefix apps/desktop run build
npm --prefix apps/desktop test
npm --prefix apps/desktop run test:e2e

# Native Tauri Rust shell tests
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml
```
