# MemCanvas

**MemCanvas** is an Agent-native, local-first **contractual compositional memory system** and interactive research canvas (**Python Core + FastAPI Local Sidecar + React Flow + Tauri v2**).

## Monorepo Architecture

- [`packages/memcanvas-core`](packages/memcanvas-core): Pure Python memory engine (Domain models, SQLite WAL + FTS5 storage, working tree & immutable snapshots, Pack/Lint/Import/Expand composition engine, structure-aware Context Compiler, ScopeManager, unified `MemoryBackend` protocol, and lightweight `ProviderGateway` for Magpie/DeepSeek/OpenAI/Ollama).
- [`packages/memcanvas-server`](packages/memcanvas-server): FastAPI local sidecar daemon (REST API, Bearer token auth, real-time WebSocket EventBus, ephemeral port handshake, and stdin/PID orphan watchdog).
- [`apps/desktop`](apps/desktop): Tauri v2 + React 19 + React Flow + `elkjs` desktop research IDE (supports both native Tauri v2 window and browser dev mode via `src/platform/bridge.ts`).
- [`benchmarks/scicanvas`](benchmarks/scicanvas) & [`experiments`](experiments): Contamination-proof `SciCanvas-Bench` scaling benchmark, deterministic programmatic verifiers, and concurrent multi-scale evaluation runners.

See [docs/architecture.md](docs/architecture.md) for the full research and engineering specification.

## Quick Start

### 1. Core Tests & Benchmarks
```bash
uv sync --all-packages
uv run pytest -v

# Run 3-scale live evaluation via local Magpie gateway (DeepSeek-V4.1-Flash)
uv run python -m experiments.run_scaling \
  --mode live --provider magpie --model workbuddy/deepseek-v4.1-flash \
  --reasoning-effort none --bg-scales 0 12 28 --budget 350 --concurrency 4
```

### 2. Run in Browser Dev Mode (Fastest UI Iteration)
```bash
# Terminal 1: Start local FastAPI server with seeded scientific demo
uv run memcanvas-server --dev --port 8765

# Terminal 2: Start React Flow UI (opens at http://127.0.0.1:1420)
npm --prefix apps/desktop run dev
```

### 3. Run Native Tauri v2 Desktop Client
Tauri automatically launches the Python `memcanvas-server` sidecar on an ephemeral localhost port with a random 256-bit Bearer token and orphan-process watchdog:
```bash
npm --prefix apps/desktop run tauri -- dev
```
*(Optional: set `MEMCANVAS_DEV_SERVER_URL=http://127.0.0.1:8765` to attach Tauri to an already running `--dev` server.)*
