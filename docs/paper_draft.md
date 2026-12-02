# MemCanvas: Contractual Compositional Memory for Long-Horizon Multi-Agent Research

> **Draft Status**: Working manuscript targeting ACL / IJCAI / ICML 2027 (all numbers verified from reproducible live logs in `experiments/runs/paper_suite_3models_3seeds/` and `experiments/runs/real_arxiv_case_study_v3/`).  
> **Companion Artifacts**: Camera-ready LaTeX tables in [paper_tables.tex](file:///Users/linkwind/Code/MemCanvas/docs/paper_tables.tex); vector scaling plot in [scaling_curves.svg](file:///Users/linkwind/Code/MemCanvas/docs/figures/scaling_curves.svg); full architectural specification in [architecture.md](file:///Users/linkwind/Code/MemCanvas/docs/architecture.md).

---

## Abstract

Long-horizon scientific literature synthesis requires LLM agents to integrate evidence across dozens to hundreds of papers while preserving subtle scope caveats, cross-paper contradictions, and versioned refutations. Existing agent memory systems face a structural dilemma: flat graphs and raw filesystems suffer from context collapse and brute-force exploration blowup as corpora scale, whereas lossy hierarchical summaries silently omit negative evidence and disqualifying constraints. We introduce **MemCanvas**, a local-first **contractual compositional memory** substrate that bridges this gap through three tightly coupled mechanisms: (1) **recursive, immutable versioned Capsules** (`@vN`) pairing agent-authored interface contracts (`purpose`, `key_claims`, `caveats_and_assumptions`) with a zero-LLM **deterministic structural linter** (`UNREPORTED_CONTRADICTION`, `UNREPORTED_QUALIFIER`, `SUPERSEDED_NODE_EXPORTED`) and inverted `detail_index` that prevent silent omission of negative evidence; (2) **DAG-composed budgeted context compilation** with session-aware `Expansion Hints`, IDF-weighted conflict-aware recursive `expand_capsule`, and three-tier provenance drill-down down to indexed PDF page chunks; and (3) **service-layer multi-agent scoped access** with transitive read-only capsule inheritance and localized refutation propagation.

Across **402 live agent runs** spanning **three distinct LLM families** (`DeepSeek-V4.1-Flash`, `GLM-5.3-Flash`, `GPT-6-Luna`) and three random seeds on **SciCanvas-Bench** (uniform opaque paper IDs, 6 to ~116 papers per task), MemCanvas significantly outperforms its controlled ablation (`ModularGraph`, disabling contractual linting, `Expansion Hints`, and conflict-aware expansion) on overall Task Success (**98.0% vs. 88.9%**, $N{=}99$ matched pairs, exact McNemar $p{=}0.0225^*$). In the large-corpus regime ($\ge 38$ papers, $N{=}72$ pairs), MemCanvas achieves **98.6% success** while cutting total tokens by **$-10.5\text{k}$** vs. `Filesystem` ($p{=}2.6\times 10^{-5}$) and **$-3.2\text{k}$** vs. `FlatGraph` ($p{=}0.0128^*$), and reducing tool calls by **$-12.7$** ($p{<}10^{-6}$) and **$-3.4$** ($p{=}1.0\times 10^{-6}$). On 10-capsule selective expansion (~116 papers), MemCanvas reaches **100.0% (18/18)** success with **$-46.8\%$ tokens** and **$-84.2\%$ tool calls** relative to `Filesystem`. Under mid-flight refutation propagation (RQ3), scoped DAG impact analysis achieves 100% consistency across all three LLM families while waking 75% fewer agents (1 vs. 4), zero redundant workers (0 vs. 2), and up to **$-67\%$ LLM calls** and **$-51\%$ tokens**. We further validate MemCanvas in a real-world dogfooding study over **7 full arXiv PDFs (161 pages, 735 chunks)**—achieving 14/14 (100%) grounded chunk citations with zero hallucinations—and honestly characterize the `<25`-paper scale crossover boundary where simple filesystems remain cheaper.

---

## 1. Introduction

Complex scientific workflows—such as conducting a multi-topic literature synthesis, reconciling conflicting empirical benchmarks, or revising a research proposal when a newly published paper refutes an earlier baseline—span dozens of heterogeneous sources and multiple collaborative sub-tasks. Unlike single-turn QA or conversational recall, scientific memory is fundamentally **compositional and adversarial**: an algorithmic claim imported from Topic A frequently becomes invalid when combined with a hardware constraint from Topic B or a protocol refutation from Topic C.

Current external memory designs for LLM agents occupy two extremes of a fidelity–scalability tradeoff:

1. **Flat Stores & Filesystems (High Fidelity, Poor Scaling)**: Storing notes in a flat semantic graph or Markdown directory preserves raw details, but forces agents to either stuff overflowing working contexts or issue escalating cascades of search/read calls as background literature grows from 10 to 100+ papers.
2. **Abstractive Summaries & Trees (Compact Context, Silent Omission)**: Compressing prior work into hierarchical summaries or opaque memory units reduces prompt size, but lossy summarization routinely drops boundary conditions, negative findings, and `contradicts`/`qualifies` edges—inducing confident **negative transfer** when downstream tasks rely on stale or unqualified claims.

Meanwhile, emerging canvas-native agent harnesses such as **JarvisHub** (JarvisX Team, 2026) have demonstrated the value of treating an editable typed-node canvas as shared workspace state behind a protocol bridge. However, without formal **compositional contracts**, **immutability**, **deterministic omission auditing**, and **scoped multi-agent invalidation**, scaling a single canvas across dozens of reusable research threads reverts to either an unwieldy global graph or brittle copy-paste summaries.

We propose **MemCanvas**, a local-first contractual compositional memory substrate implemented as a unified Python core engine, FastAPI sidecar, and Chinese-localized Tauri v2 desktop workspace. Our core thesis is that agent memory should borrow the abstraction discipline of **software modules with explicit interfaces and static type-checking**:

- Every research thread lives in an isolated **Canvas** (mutable working tree with optimistic concurrency) that can be frozen into an immutable, version-pinned **Snapshot** (`{canvas_id}@v{N}`) and published as a **Capsule**.
- A Capsule exposes a compact agent-authored **Interface Contract** (`purpose`, `key_claims`, `caveats_and_assumptions`, `exported_node_ids`) backed by a **deterministic zero-LLM structural linter** that inspects the frozen graph and records any undisclosed `contradicts`/`qualifies` caveats (`system_caveat_refs`) and a document-frequency-filtered inverted `detail_index`.
- Downstream Canvases import Capsules into a cycle-checked **Directed Acyclic Graph (DAG)**. A budgeted **ContextCompiler** surfaces compact session-aware `Expansion Hints` whenever a query matches internal `detail_index` terms or undisclosed caveats, enabling selective, conflict-aware recursive `expand_capsule` and direct 3rd-tier drill-down into indexed PDF provenance chunks (`doc_id#pN_cM`).
- In multi-agent workflows, a service-layer **ScopeManager** enforces explicit per-canvas read/write grants with transitive read-only access into imported Capsules, confining mid-flight refutation updates strictly to dependent consumers.

### Summary of Contributions
1. **Contractual Compositional Memory Architecture**: Formalization and open-source implementation of mutable Canvases, immutable versioned Capsules, deterministic omission linting, DAG composition, session-aware `Expansion Hints`, conflict-aware recursive expansion, and 3-tier PDF provenance resolution.
2. **Fair Multi-Backend Evaluation & SciCanvas-Bench**: A unified `MemoryBackend` protocol comparing `MemCanvas`, a controlled ablation (`ModularGraph`), `FlatGraph`, and `Filesystem` on identical SQLite FTS5 BM25 tokenization and uniform opaque paper IDs across scaling (6–81 papers), 10-capsule selective expansion (~116 papers), and multi-agent refutation propagation.
3. **Cross-Family Empirical & Real-arXiv Validation**: 402 live agent evaluations across DeepSeek, GLM, and GPT families establishing statistically significant ablation gains ($p{=}0.0225^*$), large-scale token/tool savings ($p{<}10^{-4}$), 75% agent-wake reduction under refutation, and a 7-paper real arXiv PDF case study (161 pages, 735 chunks, 0 hallucinated citations) documenting three concrete systems engineering lessons.

---

## 2. Related Work

We position MemCanvas directly against seven representative prior works, verified against their ingested full-text arXiv manuscripts (Section 5.4).

| System | Source | Editable Canvas | Typed Graph | Versioned Capsule | Contract + Lint | Budgeted Lazy Expand | Scoped Refutation |
|---|---|:---:|:---:|:---:|:---:|:---:|:---:|
| **MemGPT** (Packer et al., 2023) | `2310.08560` | × | × | × | × | Paging | × |
| **RAPTOR** (Sarthi et al., 2024) | `2401.18059` | × | Tree | × | × | × | × |
| **A-MEM** (Xu et al., 2025) | `2502.12110` | × | ✓ | × | × | × | × |
| **Knoll** (Zhao et al., 2025) | `2505.19335` | × | × | Module | × | × | × |
| **LEGOMem** (Han et al., 2025) | `2510.04851` | × | × | Unit | × | × | × |
| **PlugMem** (Yang et al., 2026) | `2603.03296` | × | ✓ | × | × | × | × |
| **JarvisHub** (JarvisX Team, 2026) | `2607.23588` | ✓ | ✓ | Asset ver. | × | × | × |
| **MemCanvas (Ours)** | --- | ✓ | ✓ | **DAG `@vN`** | **✓** | **✓** | **✓** |

**Virtual Context Paging & Hierarchical Trees.** MemGPT (`2310.08560#p1_c1`, `#p4_c2`) adapts OS virtual-memory paging to move chunks between archival storage and the LLM main window via chained function calls. RAPTOR (`2401.18059#p1_c1`, `#p21_c1`) recursively clusters and summarizes text into a static bottom-up retrieval tree. Neither supports mutable collaborative working graphs, versioned cross-module DAG contracts, or deterministic caveat auditing.

**Graph-Based & Modular Agent Memory.** A-MEM (`2502.12110#p1_c1`, `#p5_c5`) constructs a Zettelkasten-inspired network of dynamically linked notes that evolve within a single agent's store. PlugMem (`2603.03296#p1_c1`, `#p18_c3`) organizes episodic memory into a compact, task-agnostic knowledge-centric graph plugin. LEGOMem (`2510.04851#p1_c1`, `#p1_c4`) decomposes multi-agent workflow trajectories into modular procedural units distributed between an orchestrator and specialized workers. Knoll (`2505.19335#p1_c1`, `#p18_c6`) creates a user-authored ecosystem of shareable knowledge modules automatically injected into LLM prompts. While each advances modularity or graph indexing, none binds modules to immutable version-pinned snapshots with deterministic structural linting and recursive conflict-aware lazy expansion.

**Canvas-Native Agent Harnesses (Nearest Neighbor: JarvisHub).** JarvisHub (`2607.23588#p1_c1`, `#p3_c3`) is our closest contemporary neighbor: it treats an editable canvas as workspace, external memory, action space, and shared project state, modeling multimodal artifacts, dependencies, versions, and feedback as typed canvas nodes and links across a three-layer architecture (canvas state layer, protocol bridge validating authorized actions, and agent runtime). Accordingly, we **explicitly do not claim** novelty for "editable canvas-as-memory" or "protocol-mediated typed canvas graphs." Instead, MemCanvas's defensible contribution sits at the **intersection of three mechanisms** absent in JarvisHub's artifact-centric canvas: (1) freezing an entire research Canvas into an immutable versioned **Capsule** governed by an explicit interface contract and deterministic structural omission linter; (2) **DAG-level recursive composition** with budgeted `Expansion Hints` and conflict-aware lazy expansion; and (3) **service-layer multi-agent scoping** that localizes mid-flight refutation updates without waking unaffected workers.

---

## 3. MemCanvas Architecture

```mermaid
flowchart LR
    PDF["Raw PDF / arXiv Corpus\n(SQLite FTS5 doc_chunks)"] -->|source_ref: doc#pN_cM| C1["Topic Canvas A\n(Working Tree @rev)"]
    C1 -->|"pack_canvas + Structural Linter\n(UNREPORTED_QUALIFIER / CONTRADICTION)"| CAP1["Immutable Capsule A @v1\nContract + detail_index + system_caveat_refs"]
    C2["Topic Canvas B"] -->|pack_canvas| CAP2["Immutable Capsule B @v1"]
    CAP1 -->|"import_capsule (DAG check)"| COMP["Synthesis Canvas C\n(Scoped Read/Write)"]
    CAP2 -->|"import_capsule (DAG check)"| COMP
    COMP -->|"ContextCompiler (budget B)\nSession-Aware Expansion Hints"| AGENT["LLM AgentRuntime\n(upsert_nodes_batch / link_nodes_batch)"]
    AGENT -->|"expand_capsule (IDF + Conflict-Aware)"| CAP1
    AGENT -->|"3rd-Tier inspect(doc#pN_cM)"| PDF
```

### 3.1 Dual-State Storage & Atomic Optimistic Concurrency
Every Canvas $G = (V, E, r)$ maintains a mutable working tree indexed by SQLite FTS5 (`working_nodes`, `working_edges`, `fts_nodes`) at monotonic revision $r$, strictly separated from immutable frozen **Snapshots** $S_v = (V_v, E_v)$ created via `commit_snapshot` (`@HEAD` references are automatically frozen to `@vN`). Visual UI coordinates (`x, y, pinned_by_user`) reside in an isolated `canvas_view_state` table so human layout adjustments never bump semantic `working_rev`.

All mutations validate optimistic concurrency (`expected_rev`). Importantly, because modern tool-calling LLMs routinely emit parallel write calls in a single turn—causing self-locking `RevisionConflictError` loops under single-write semantics—MemCanvas provides atomic batch primitives `upsert_nodes_batch` (`nodes=[...]`) and `link_nodes_batch` (`edges=[...]`), committing multiple semantic updates in a single SQLite transaction and revision increment.

### 3.2 Agent-Authored Capsules & Zero-LLM Deterministic Structural Linting
Publishing a Canvas via `pack_canvas` freezes Snapshot $S_v$ and produces an immutable Capsule:
$$\mathcal{C} = \bigl(S_v,\; \mathcal{K},\; \mathcal{I}_{\text{detail}},\; \mathcal{L}\bigr)$$
where $\mathcal{K} = (\text{purpose}, \text{key\_claims}, \text{caveats\_and\_assumptions}, V_{\text{export}})$ is an agent-authored interface contract, $\mathcal{I}_{\text{detail}}$ is a deterministic inverted index over internal node terms (filtering high-document-frequency stop terms with $\text{DF} > 0.6$ to prevent noisy matching), and $\mathcal{L}$ is the set of warnings produced by a **zero-LLM deterministic structural linter** inspecting $S_v$:

1. **`UNREPORTED_CONTRADICTION`**: Any active `contradicts` edge incident to an exported claim/evidence node whose source node is omitted from `caveats_and_assumptions`.
2. **`UNREPORTED_QUALIFIER`**: Any active `qualifies` edge restricting an exported node whose qualifying condition is omitted from `caveats_and_assumptions`.
3. **`SUPERSEDED_NODE_EXPORTED`**: Any node in $V_{\text{export}}$ targeted by an incoming `supersedes` edge.

All offending internal node references are recorded immutably in `system_caveat_refs` on the Capsule, guaranteeing that lossy agent summarization **cannot silently hide negative evidence** from downstream consumers. Importing a Capsule into another Canvas (`import_capsule`) verifies DAG acyclicity via NetworkX (`CycleDetectedError`) and protects referenced snapshots from deletion (`SnapshotInUseError`).

### 3.3 Budgeted Context Compilation, Session-Aware Hints & Conflict-Aware Expansion
At each step $t$ under strict token budget $B$, `ContextCompiler` ranks working nodes using an interpretable linear utility over query term overlap, structural dependency centrality (doubling weight for `contradicts`/`qualifies` edges), node-kind priority, and normalized token cost, while dynamically reserving up to $B/3$ tokens for compact **`Expansion Hints`**.

An `Expansion Hint` is emitted for an imported Capsule $\mathcal{C}$ whenever either (a) query/open-question terms hit $\mathcal{I}_{\text{detail}}$ or (b) $\mathcal{C}.\text{system\_caveat\_refs} \neq \emptyset$ (prioritizing capsules with undisclosed caveats first). Crucially, `TaskState` tracks `expanded_capsule_ids` across steps; once an agent expands $\mathcal{C}$, `ContextCompiler` suppresses repeated hints for $\mathcal{C}$ within that session, preventing stateless re-verification loops.

When invoked, `expand_capsule` performs recursive, budget-bounded subgraph selection (`max_nodes_per_capsule=8`, accounting for JSON and edge token overhead) combining IDF-weighted lexical scoring with **conflict-aware closure**: if a selected node has incident `contradicts`, `qualifies`, or `supersedes` edges, its opposing endpoints are automatically pulled into the expansion window. Finally, `inspect` supports **3rd-tier provenance drill-down**: passing a document `source_ref` (`arxiv_2603_03296#p1_c1`) resolves directly into SQLite `doc_chunks`, returning exact PDF page text and surrounding window anchors.

### 3.4 Service-Layer Scoped Access & Refutation Propagation
All engine calls pass through a service-layer `ScopeManager` enforcing per-canvas ACL roles (`read`, `write`, `admin`). Agents granted access to a composite Canvas automatically inherit **transitive read-only access** into its imported immutable Capsules without exposing unrelated workspace Canvases. When a mid-flight refutation updates source Canvas $A$ to `@v2`, deterministic dependency traversal over `capsule_imports` identifies strictly those downstream Canvases referencing $A$, waking only affected consumers while unaffected domain workers remain asleep.

---

## 4. Experimental Setup

### 4.1 Unified `MemoryBackend` Protocol & Baselines
To guarantee fair evaluation without retrieval or tokenization confounds, all four backends share the identical `AgentRuntime` loop, identical system prompt, identical tool-free final synthesis turn on step exhaustion, and identical SQLite FTS5 BM25 search engine:

1. **`MemCanvas` (Full)**: Canvas + immutable Capsules + deterministic structural linter + session-aware `Expansion Hints` + conflict-aware recursive `expand_capsule` + typed edges.
2. **`ModularGraph` (Controlled Ablation)**: Identical modular Canvas/Capsule storage and expansion tool, but **disabling** `Expansion Hints`, deterministic linter warnings, and conflict-aware expansion closure—isolating the exact causal effect of MemCanvas's contractual mechanisms.
3. **`FlatGraph`**: All topic nodes and typed edges merged into one flat global graph with FTS5 search and neighbor inspection (no capsule abstraction or scoping).
4. **`Filesystem`**: Topic directories containing identical `README.md` summaries and individual Markdown paper notes (`list_dir`, `read_file`, `search_files` over FTS5).

### 4.2 SciCanvas-Bench & Anti-Leakage Controls
We evaluate across three benchmark suites:
- **RQ1 — Corpus Scaling (`bg = 0, 12, 28`)**: 3 multi-topic scientific synthesis tasks (retrieval under VRAM constraints, recursive 2-hop protocol obsolescence, and 3-topic synthesis with adversarial distractor) scaled with realistic lexical background papers to **~6, ~38, and ~81 papers/task**. Crucially, **all core and background papers receive uniform sequential opaque IDs (`P-T{k}-001 .. P-T{k}-033`)** and shuffled insertion orders, completely eliminating filename/ID leakage.
- **RQ2 — 10-Capsule Selective Expansion (`~116 papers/task`)**: Target canvases mount 10 capsules (2–3 critical capsules containing hidden caveats/refutations + 7–8 plausible adjacent-domain capsules, uniform IDs `P-M01-001 .. P-M10-015`).
- **RQ3 — Multi-Agent Mid-Flight Refutation Propagation**: Three domain workers (`index`, `proto`, `eval`) plus a Coordinator maintain a joint research proposal; breaking refutation `P-REFUTE-2026` invalidates `HeliosIndex` inside `mod_index` while `Kestrel-v2` and `Bootstrap-CI` must remain preserved. We compare `memcanvas_scoped` against `flat_broadcast`.

### 4.3 Models, Seeds, Metrics & Statistical Testing
We evaluate **three independent LLM families** via a unified OpenAI-compatible gateway (`temperature=0.0`, `max_steps=8`, `max_total_tokens=65000`, `working_budget=350` for RQ1, `750` for RQ2, `500` for RQ3):
- **`workbuddy/deepseek-v4.1-flash`** (DeepSeek family; `reasoning_effort="none"`)
- **`workbuddy/glm-5.3-flash`** (Zhipu GLM family)
- **`codex/gpt-6-luna`** (OpenAI GPT family)

Every RQ1 and RQ2 configuration is repeated across **3 random seeds (`42, 101, 202`)**, yielding **396 RQ1/RQ2 runs + 6 RQ3 runs = 402 live runs** (total API cost: **\$0.8011**, zero runtime errors). We report **Task Success** (strict conjunction of constraint satisfaction, conflict detection, zero negative transfer, and citation validity), **Constraint Satisfaction**, **Negative Transfer Rate** ($\downarrow$), **Total LLM Tokens** ($\downarrow$), and **Tool Calls** ($\downarrow$), accompanied by **95% percentile bootstrap confidence intervals** (5,000 resamples) and **exact two-sided paired sign / McNemar tests** over matched `(suite, scale, model, seed, task)` tuples.

---

## 5. Experimental Results

![SciCanvas-Bench Scaling Curves](file:///Users/linkwind/Code/MemCanvas/docs/figures/scaling_curves.svg)

### 5.1 RQ1: Scaling Behavior & the Scale Crossover Law

Table 2 in [paper_tables.tex](file:///Users/linkwind/Code/MemCanvas/docs/paper_tables.tex) reports pooled 3-model × 3-seed metrics across all four regimes:

| Regime (Avg. Papers) | Backend | N | Success [95% CI] | Constraint | Neg. Trans. ↓ | Avg Tokens [95% CI] | Avg Tools ↓ |
|---|---|---:|---:|---:|---:|---:|---:|
| **RQ1 · `bg=0` (~6p)** | `memcanvas` | 27 | 96.3% [88.9, 100.0] | 1.00 | 0.01 | 18,287 [13.9k, 22.7k] | **5.5** |
| | `modular_graph` | 27 | 85.2% [70.4, 96.3] | 0.96 | 0.01 | 19,189 [14.7k, 24.2k] | 5.7 |
| | `flat_graph` | 27 | **100.0%** [100, 100] | 1.00 | 0.00 | 14,822 [12.3k, 17.3k] | 7.6 |
| | `filesystem` | 27 | **100.0%** [100, 100] | 1.00 | 0.00 | **8,497** [6.8k, 10.1k] | 8.4 |
| **RQ1 · `bg=12` (~38p)** | `memcanvas` | 27 | **96.3%** [88.9, 100.0] | **1.00** | 0.01 | 23,614 [18.1k, 29.5k] | **6.7** |
| | `modular_graph` | 27 | 88.9% [74.1, 100.0] | 1.00 | 0.00 | 26,663 [19.9k, 33.6k] | 6.7 |
| | `flat_graph` | 27 | **96.3%** [88.9, 100.0] | 0.99 | 0.00 | **23,599** [19.4k, 28.3k] | 9.9 |
| | `filesystem` | 27 | 88.9% [77.8, 100.0] | 1.00 | 0.00 | 31,130 [26.4k, 35.8k] | 18.1 |
| **RQ1 · `bg=28` (~81p)** | `memcanvas` | 27 | **100.0%** [100, 100] | **1.00** | **0.00** | **21,563** [17.2k, 26.1k] | **6.1** |
| | `modular_graph` | 27 | 88.9% [74.1, 100.0] | 0.96 | 0.00 | 25,289 [19.0k, 31.9k] | 6.2 |
| | `flat_graph` | 27 | **100.0%** [100, 100] | 1.00 | 0.00 | 24,690 [20.4k, 28.9k] | 9.1 |
| | `filesystem` | 27 | 92.6% [81.5, 100.0] | 1.00 | 0.00 | 32,087 [27.4k, 37.1k] | 15.2 |
| **RQ2 · `10cap` (~116p)** | `memcanvas` | 18 | **100.0%** [100, 100] | **1.00** | **0.00** | **16,798** [12.3k, 21.7k] | **3.8** |
| | `modular_graph` | 18 | 94.4% [83.3, 100.0] | 0.94 | 0.00 | 18,802 [14.4k, 23.6k] | 5.4 |
| | `flat_graph` | 18 | 88.9% [72.2, 100.0] | 1.00 | 0.03 | 25,110 [18.3k, 32.2k] | 8.6 |
| | `filesystem` | 18 | 88.9% [72.2, 100.0] | 1.00 | 0.00 | 31,572 [27.4k, 35.5k] | 24.1 |

**Key Finding 1 (Scale Crossover Law).** At trivial corpus sizes (`~6` papers), brute-force `Filesystem` reading costs only 8.5k tokens (100% success), whereas MemCanvas incurs fixed capsule contract metadata overhead (18.3k tokens). However, as soon as the corpus crosses **~25–38 papers**, `Filesystem` token cost jumps nearly $4\times$ (31.1k–32.1k tokens) and tool calls double-to-triple (15.2–24.1), while MemCanvas's cost stays **nearly flat** (16.8k–23.6k tokens, 3.8–6.7 tools) and accuracy climbs to **100.0%** at both 81 and 116 papers. Across the large-scale regime ($\ge 38$ papers, $N{=}72$ matched pairs):
- **Tokens**: MemCanvas saves **$-10,459$ tokens/task** vs. `Filesystem` (W-L-T = 54–18, exact $p{=}0.000026^{***}$) and **$-3,245$ tokens/task** vs. `FlatGraph` (W-L-T = 47–25, exact $p{=}0.0128^*$).
- **Tool Calls**: MemCanvas saves **$-12.72$ calls/task** vs. `Filesystem` (W-L-T = 71–1, $p{<}10^{-6}$) and **$-3.44$ calls/task** vs. `FlatGraph` (W-L-T = 52–13–7, $p{=}1.0\times 10^{-6}$).

### 5.2 RQ2: Controlled Ablation & Cross-Model Generalization

**Key Finding 2 (Causal Value of Contractual Linting & Expansion Hints).** Across all **99 matched pairs**, `MemCanvas` significantly outperforms its controlled ablation `ModularGraph` on Task Success (**98.0% vs. 88.9%**, W-L-T = 11–2–86, exact McNemar **$p{=}0.0225^*$**), while also using fewer tokens ($-2,458$ tok) and achieving higher constraint satisfaction (1.00 vs. 0.97). Simply splitting memory into modular graphs without deterministic caveat linting and `Expansion Hints` causes agents to trust lossy contracts and miss hidden disqualifiers.

**Key Finding 3 (10-Capsule High-Distractor Regime).** When mounting 10 capsules (~116 papers, $N{=}18$ pairs), `MemCanvas` achieves **100.0% (18/18)** success using only **16.8k tokens** and **3.8 tool calls**—cutting tokens by **$-46.8\%$** ($p{=}0.0075^{**}$) and tool calls by **$-84.2\%$** (W-L-T = 18–0, $p{=}0.000008^{***}$) vs. `Filesystem`, and cutting tokens by **$-33.1\%$** ($p{=}0.0309^*$) and tool calls by **$-55.8\%$** (W-L-T = 17–0–1, $p{=}0.000015^{***}$) vs. `FlatGraph`.

**Cross-Model Robustness.** MemCanvas achieves **97.0%** on `DeepSeek-V4.1-Flash` (lowest tokens: 24.7k vs. 28.7k–30.0k), **97.0%** on `GLM-5.3-Flash` (lowest tokens: 8.2k vs. 11.1k–18.0k), and **100.0% (33/33)** on `GPT-6-Luna`—where `ModularGraph` and `Filesystem` both drop to **78.8% (26/33)**.

### 5.3 RQ3: Multi-Agent Scoped Refutation Propagation

| Model Family | Protocol | Consistency | Agents Woken ↓ | Redundant Workers ↓ | LLM Calls ↓ | Total Tokens ↓ | Tool Calls ↓ |
|---|---|---:|---:|---:|---:|---:|---:|
| `deepseek-v4.1-flash` | `memcanvas_scoped` | **PASS** | **1** | **0** | **5** (-67%) | **21,421** (-51%) | **9** (-59%) |
| `deepseek-v4.1-flash` | `flat_broadcast` | PASS | 4 | 2 | 15 | 43,807 | 22 |
| `glm-5.3-flash` | `memcanvas_scoped` | **PASS** | **1** | **0** | **6** (-54%) | **16,780** (-38%) | **6** (-54%) |
| `glm-5.3-flash` | `flat_broadcast` | PASS | 4 | 2 | 13 | 27,219 | 13 |
| `codex/gpt-6-luna` | `memcanvas_scoped` | **PASS** | **1** | **0** | **6** (-14%) | **32,063** (-11%) | **5** (-64%) |
| `codex/gpt-6-luna` | `flat_broadcast` | PASS | 4 | 2 | 7 | 35,938 | 14 |

Across all three LLM families, DAG-scoped impact analysis achieves **100% proposal consistency** while eliminating broadcast storms completely (**1 vs. 4 agents woken**, **0 vs. 2 redundant workers**, and **54%–64% fewer tool calls**).

### 5.4 Layer-2 Real-World arXiv Case Study & Systems Engineering Lessons

To test MemCanvas outside synthetic tasks, we dogfooded the full pipeline on the **7 real arXiv PDFs** cited in Section 2 (**161 pages, 735 indexed FTS5 chunks**), organizing them into 3 thematic Canvases (`lit_paging_tree`, `lit_graph_modular`, `lit_canvas_ecosystem`), packing 3 immutable Capsules (the deterministic linter caught `UNREPORTED_QUALIFIER` on all three), and running a controlled synthesis comparison (`workbuddy/deepseek-v4.1-flash`, `budget=500`) on `comp_memcanvas_gap`:

| Backend | 7-Paper Coverage | arXiv ID Recall | Valid PDF Chunk Citations | Hallucinated ↓ | JarvisHub Diff | Tool Calls ↓ | Total Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| `memcanvas` | **7/7 (100%)** | **100%** | **14/14 (100%)** | **0** | **YES** | **12** | 54,191* |
| `flat_graph` | 7/7 (100%) | 100% | 14/14 (100%) | 0 | YES | 17 | 45,796 |
| `filesystem` | 7/7 (100%) | 100% | 14/14 (100%) | 0 | YES | 18 | **28,543** |

*\*Note on token decomposition*: `memcanvas` retrieved all 14 evidence nodes across all 7 papers in Steps 1–2 via 3 capsule expansions (only ~12.4k tokens) and then voluntarily used Steps 4–6 to persist 7 grounded synthesis nodes and typed edges back onto `comp_memcanvas_gap`, whereas `flat_graph` and `filesystem` performed read-only synthesis. On a 7-paper read-all corpus, `filesystem` remains cheaper in total tokens—consistent with our Scale Crossover Law.

**Three Systems Lessons Uncovered Only Through Real-PDF Dogfooding:**
1. *Parallel Optimistic Concurrency Self-Locking*: LLMs routinely emit parallel `upsert_node` calls sharing the same `expected_rev`, triggering self-inflicted `RevisionConflictError` retries. Exposing atomic `upsert_nodes_batch` (mirroring `link_nodes_batch`) eliminated parallel write conflicts completely.
2. *Stateless Hint Nag Loops*: Re-emitting `Expansion Hints` on every step after a capsule was already expanded misled agents into redundant re-verification loops. Tracking `expanded_capsule_ids` in `TaskState` resolved the loop cleanly.
3. *Natural 3rd-Tier Provenance Expectation*: Agents spontaneously passed `source_ref` (`arxiv_2603_03296#p1_c1`) to `inspect` expecting to read raw PDF chunks; supporting `resolve_source_ref` directly inside `inspect` completed seamless 3-tier drill-down (`Capsule Contract → Internal Node → PDF Page Chunk`).

---

## 6. Error Analysis, Limitations & Boundary Conditions

1. **Scale Crossover Boundary ($<25$ Papers)**: When a task spans fewer than ~20 short notes and requires reading nearly all of them, `Filesystem` achieves equal accuracy at lower token cost than contractual capsule wrapping. MemCanvas is designed specifically for **multi-topic, long-horizon, high-distractor corpora ($\ge 35$ papers)** and evolving multi-agent workspaces.
2. **Error Analysis of MemCanvas's 2/99 Failures**: Across all 99 RQ1/RQ2 runs, MemCanvas failed only twice (`DeepSeek-V4.1-Flash` seed 42 `bg=0` and `GLM-5.3-Flash` seed 101 `bg=12`), both on `sci_comp_03_three_topic_distractor`. In both cases, `constraint_satisfaction` was **1.00** and `citation_f1` was **0.89**, but the model cited one distractor paper alongside valid supporting evidence (`negative_transfer = 0.25`). Tightening schema separation between supporting vs. rejected citations in prompts could further reduce this residual 2% edge error.
3. **Scope of Real-World Validation**: While our 7-paper arXiv case study validates end-to-end PDF ingestion, FTS5 chunk grounding, and desktop provenance navigation, larger multi-hundred-paper real-PDF benchmarks with human expert rubrics remain valuable future work.
4. **Concurrent Multi-Human Branch Merging**: Currently, MemCanvas enforces single-writer optimistic concurrency per Canvas working tree; extending versioned snapshots to three-way semantic graph merges across simultaneous human and agent branches is a natural next step.

---

## 7. Conclusion

MemCanvas demonstrates that borrowing **contractual modularity, static omission linting, DAG composition, and scoped access control** from software engineering offers a practical, empirically validated path past the context-collapse vs. abstraction-loss dilemma in long-horizon agent memory. Across 402 live runs spanning DeepSeek, GLM, and GPT model families—and a real 7-paper arXiv PDF dogfooding study—MemCanvas significantly improves accuracy over unlinted modular memory ($p{=}0.0225^*$), slashes large-scale token and tool overhead relative to flat graphs and filesystems ($p{<}10^{-4}$), and isolates multi-agent refutation updates with zero redundant worker wakes.

---

## References (BibTeX)

```bibtex
@article{packer2023memgpt,
  title={MemGPT: Towards LLMs as Operating Systems},
  author={Packer, Charles and Wooders, Sarah and Lin, Kevin and Fang, Vivian and Patil, Shishir G. and Stoica, Ion and Gonzalez, Joseph E.},
  journal={arXiv preprint arXiv:2310.08560},
  year={2023}
}

@inproceedings{sarthi2024raptor,
  title={RAPTOR: Recursive Abstractive Processing for Tree-Organized Retrieval},
  author={Sarthi, Parth and Abdullah, Salman and Tuli, Aditi and Khanna, Shubh and Goldie, Anna and Manning, Christopher D.},
  booktitle={International Conference on Learning Representations (ICLR)},
  year={2024}
}

@article{xu2025amem,
  title={A-Mem: Agentic Memory for LLM Agents},
  author={Xu, Wujiang and Liang, Zujie and Mei, Kai and Gao, Hang and Tan, Juntao and Zhang, Yongfeng},
  journal={arXiv preprint arXiv:2502.12110},
  year={2025}
}

@article{zhao2025knoll,
  title={Knoll: Creating a Knowledge Ecosystem for Large Language Models},
  author={Zhao, Dora and Yang, Diyi and Bernstein, Michael S.},
  journal={arXiv preprint arXiv:2505.19335},
  year={2025}
}

@article{han2025legomem,
  title={LEGOMem: Modular Procedural Memory for Multi-agent LLM Systems for Workflow Automation},
  author={Han, Dongge and Couturier, Camille and Madrigal Diaz, Daniel and Zhang, Xuchao and R{\"u}hle, Victor and Rajmohan, Saravan},
  journal={arXiv preprint arXiv:2510.04851},
  year={2025}
}

@article{yang2026plugmem,
  title={PlugMem: A Task-Agnostic Plugin Memory Module for LLM Agents},
  author={Yang, Ke and Chen, Zixi and He, Xuan and Jiang, Jize and Galley, Michel and Wang, Chenglong and Gao, Jianfeng and Han, Jiawei and Zhai, ChengXiang},
  journal={arXiv preprint arXiv:2603.03296},
  year={2026}
}

@article{jarvisx2026jarvishub,
  title={JarvisHub: An Open Harness for Canvas-Native Multimodal Creative Agents},
  author={{JarvisX Team}},
  journal={arXiv preprint arXiv:2607.23588},
  year={2026}
}
```
