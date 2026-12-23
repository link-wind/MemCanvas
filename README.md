# MemCanvas — Auditable Contractual Memory for Coding Agents

**MemCanvas** is a lightweight, local-first **auditable contractual memory engine** (Python SDK + CLI + MCP + Skill + Lifecycle Hooks) built to prevent *Silent Omission* in long-horizon AI agents.

It stores versioned project architecture, decisions, caveats, and code-drift fingerprints in a portable single-file SQLite WAL database (`.memcanvas/memcanvas.db`) that any coding agent (**Claude Code**, **Codex CLI**, **Cursor**, **Antigravity**, or the **[MemHarness](../MemHarness)** multi-CLI workbench) can share without lock-in.

---

## Why MemCanvas?

Standard RAG and flat chat summaries silently drop critical preconditions, contradictions, and caveats under compression (*Silent Omission*). MemCanvas combines **two complementary memory tiers**:

1. **Hot Path (Every Turn — Zero Extra LLM Calls)**
   - **Pre-turn Ambient Recall** (`memcanvas ambient`): matches active rules & decisions and flags stale `code_ref` SHA-256 fingerprints with `[code drift]`.
   - **Post-turn Safe Capture** (`memcanvas extract`): deterministically extracts explicit decisions/conventions while rejecting secrets (API keys, private keys, JWTs) and prompt injections.
   - **Bounded Maintenance** (`memcanvas tidy` / `memory_salvage`): `L<n>#<hash>` anchored cleanup with a hard `<= 25%` loss cap, owner-decision protection, and one-click undo.
2. **Cold Path (Milestones & Cross-Module Contracts)**
   - **Versioned Semantic Graph (`Workspace -> Canvas -> Capsule -> Context`)** with `expected_rev` optimistic locking and immutable snapshots (`{canvas_id}@v{N}:{node_id}`).
   - **Static L1/L2/L3 Composition Validator**: detects diamond version skew (L1), conflicting constraints/stale imports, and unstated `contradicts` / `qualifies` / `supersedes` risk edges (L2) with **zero extra LLM calls**, automatically attaching `system_caveat_refs`.
   - **Stratified Context Compiler**: protects token budget floors for pinned items, caveats, and decisions with a node-level `CompilationReport` audit log and single-call cross-canvas routing (`route_and_compile`).
   - **Code Drift & Impact Routing**: AST symbol indexing + `code_ref` SHA-256 fingerprints + DAG `trace_impact` to notify only affected downstream modules.

---

## 1-Minute Quickstart (Claude Code / Codex / Cursor / Antigravity)

```bash
# 1. Install MemCanvas core + MCP server
uv sync

# 2. Initialize portable project memory in your repo (<repo>/.memcanvas/memcanvas.db)
uv run memcanvas init /path/to/your-repo

# 3. Install MCP + SKILL.md into your coding agent (slim profile = 5 tools, ~60% less schema overhead)
uv run memcanvas install --target claude --scope project --path /path/to/your-repo --profile slim
# Targets supported: claude | codex | cursor | antigravity | all
```

### Claude Code Plugin (MCP + Skill + Lifecycle Hooks)
Ready-to-load plugin manifest with `UserPromptSubmit` (`memcanvas ambient`) and `Stop` (`memcanvas extract`) hooks lives in [`integrations/claude-code-plugin/`](integrations/claude-code-plugin/).

### MCP Profiles
- **`--profile slim`** (5 tools, recommended for daily coding): `memcanvas_compile`, `memcanvas_overview`, `memcanvas_mutate`, `memcanvas_expand`, `memcanvas_sync_drift`.
- **`--profile full`** (10 tools, default): adds `memcanvas_init_repo`, `memcanvas_pack`, `memcanvas_propose`, `memcanvas_trace_impact`, `memcanvas_memory`.

---

## Repository Structure

```text
MemCanvas/
├── packages/
│   ├── memcanvas-core/     # Pure contractual memory engine + `memcanvas` CLI (zero FastAPI/harness deps)
│   └── memcanvas-mcp/      # Lean JSON-RPC 2.0 MCP server (`memcanvas-mcp`, 10 full / 5 slim tools)
├── integrations/           # Official Skill, Claude Code Plugin + Hooks, Codex / Cursor / Antigravity configs
├── research/memcanvas-eval/# Optional research baselines (DenseRAG, FlatGraph, RAPTOR, A-Mem, LongContext)
├── benchmarks/             # SciCanvas, RealSciCanvas (46 PDFs, 1.03M tokens), LongMemEval adapters
├── experiments/            # Reproducible evaluation sweeps & statistical analysis
└── tests/                  # Core invariants, contracts, compiler, MCP, CLI hooks & research suites
```

---

## Research Evaluation Highlights

- **Silent Omission Rescue (12.0–12.7× compression)**: autonomous LLM summaries missed **34.8% (40/115)** of recorded risk edges; MemCanvas's zero-LLM static linter rescued **100% (47/47)**, lifting downstream verification from **2/4 to 4/4**.
- **RealSciCanvas (46 real PDFs, 1.03M tokens)**: **47.2%** strict pass rate vs. DenseRAG **25.0%**, FlatGraph **33.3%**, Filesystem **37.5%**, reducing hallucination rate from **47.8% to 29.3%**.
- **Multi-Agent Change Routing (`trace_impact`, 48 revision scenarios)**: **100% (48/48)** exact wake-up accuracy, eliminating 136 redundant calls and saving **~60% tokens** (650K vs. 1.62M).

---

## Ecosystem: MemHarness

Looking for the full **Multi-CLI Agent Harness & Memory Control Plane** (Codex / Claude Code / Gemini / Antigravity unified drivers, Git Worktree isolation, hidden-ref turn checkpoints & rewind, Role Bots, Look Around, Host MCP delivery, static repo guards, and Tauri v2 desktop workbench)?

See the companion repository **MemHarness** (`../MemHarness`), which embeds `memcanvas-core` and `memcanvas-mcp` as its default auditable memory module and shares the exact same `.memcanvas/memcanvas.db` store.
