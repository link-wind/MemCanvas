# MemCanvas Main-Track Research Blueprint (ACL / EMNLP / ICML / ICLR / IJCAI)

> Aligned via structured design interview on 2026-12-02. This document is the single source of truth governing the paper's core scientific thesis, formal claims, baseline matrix, three-layer benchmark portfolio, and 4-phase execution plan.

---

## 1. Locked Strategic Positioning

| Dimension | Final Decision |
|---|---|
| **Target Track** | AI / NLP / ML Top-Tier **Main Track** (ACL / EMNLP / ICML / ICLR / IJCAI); Tauri v2 Chinese desktop app serves as open-source system prototype & companion Figure 1 artifact |
| **Core Problem** | **The Abstraction–Fidelity Paradox in Compositional Agent Memory**: compressing completed reasoning into reusable modules scales token cost, yet lossy LLM abstraction systematically triggers **Silent Omission** of `contradicts` / `qualifies` / `supersedes` caveats, causing downstream **Negative Transfer** and **Stale Dependency Propagation** |
| **Core Contribution** | **Auditable Contractual Memory**: immutable versioned **Capsules** (`@vN`) pairing LLM-authored soft contracts with a zero-LLM **deterministic structural linter** (`system_caveat_refs`), epistemic fault-driven lazy expansion (`Expansion Hints` + conflict-aware `expand_capsule`), and exact DAG-scoped refutation propagation |
| **Role of "Canvas"** | Mutable working-graph workspace substrate (co-editable by humans & agents) that freezes into immutable Capsules; **explicitly NOT claimed as UI novelty** (cleanly separated from JarvisHub `2607.23588`) |
| **Formal Guarantees** | 2 provable structural propositions (**Soundness Against Silent Structural Omission** & **Exactness/Minimality of DAG Refutation Scope**) + asymptotic token-complexity scaling bound + quantitative **two-stage error decomposition** (*Stage-1 Extraction Recall* vs. *Stage-2 Abstraction Retention / Linter Rescue Rate*) |

---

## 2. Killer Experiment & Three-Layer Benchmark Portfolio

### Layer A — True End-to-End Autonomous Authoring (Killer Experiment)
- **Protocol**:
  1. **Stage 1 (Topic Building & Self-Packing)**: **Agent A** reads raw topic documents in isolated local context, builds a topic Canvas (`evidence`, `claim`, typed `contradicts`/`qualifies`/`supersedes` edges), and **autonomously authors & packs** its own `CapsuleContract` (zero oracle contract injection!).
  2. **Audit Measurement**: Measure the **Natural LLM Silent Omission Rate** — how often real LLMs (`DeepSeek-V4.1-Flash`, `GLM-5.3-Flash`, `GPT-6-Luna`, plus flagship model) organically omit caveats they themselves recorded in the topic graph when summarizing the contract!
  3. **Stage 2 (Downstream Composition)**: **Agent B** solves cross-topic synthesis tasks using Agent A's self-authored capsules — directly comparing **MemCanvas (Linter rescues Agent A's real omissions)** vs. **Unlinted Modular / RAPTOR / A-MEM / Dense RAG / Long-Context**.
- **Two-Stage Error Decomposition**: Reports *(a) Stage-1 Extraction Recall*, *(b) Natural Contract Omission Rate*, *(c) Deterministic Linter Rescue Rate*, and *(d) End-to-End Downstream Accuracy & Negative Transfer*.

### Layer B — Independent External Public Benchmark (`LongMemEval`)
- **Slices**: `knowledge-update` (temporal fact superseding / refutation) + `multi-session` (cross-session compositional reasoning), **30–50 real tasks**.
- **Purpose**: Eliminates "custom benchmark bias" and connects MemCanvas directly to the A-MEM / PlugMem / Mem0 / Zep Agent Memory evaluation ecosystem.

### Layer C — Real-World Scientific Literature (`RealSciCanvas`) + Compositional Stress (`SciCanvas-Hard`)
- **`RealSciCanvas` (40–50 real arXiv PDFs, 15–20 diverse cross-paper tasks)**: Real papers spanning Agent Memory, RAG, Long-Context, and Multi-Agent Systems with genuine cross-paper limitations, metric caveats, and version updates, run under End-to-End Autonomous Packing.
- **`SciCanvas-Hard` (12–15 diverse compositional tasks + 12 RQ3 DAG topologies)**:
  - Deep **3–4 hop recursive capsule chains** (`A → B → C → D`), high-similarity distractors (100–200 papers), tight budgets — designed to break the 96–100% ceiling effect seen on `FlatGraph`.
  - **RQ3 Multi-Topology Refutation Benchmark (12 DAG topologies)**: leaf refutation, mid-DAG cascade, diamond-DAG convergence, multi-version upgrade (`@v1 → @v2 → @v3`), and **irrelevant-update zero-wake tests**.

---

## 3. Unified 6-Baseline SOTA Matrix & 5 Single-Component Ablations

All baselines execute inside the unified `MemoryBackend` protocol with identical `AgentRuntime`, identical LLM backbones, and identical token/tool/cost accounting:

1. **`Long-Context Full-Stuffing`** — injects full corpus directly into the model context window (answers *"why not just use 128k–1M context?"*, measuring Context Rot & $10\times$–$30\times$ cost blowup).
2. **`Dense Vector RAG`** — local lightweight embedding (`BAAI/bge-small-en-v1.5` via `fastembed` / ONNX, deterministic, zero embedding API cost) top-$k$ chunk retrieval.
3. **`RAPTOR`** — faithful recursive embedding-clustering + hierarchical abstractive summary tree retrieval.
4. **`A-MEM`** — faithful Zettelkasten-style dynamic note generation, embedding-guided linking, and note attribute evolution.
5. **`FlatGraph`** — unified BM25/hybrid flat semantic graph (no capsules, no scoping).
6. **`Filesystem`** — hierarchical Markdown workspace (`list_dir`, `read_file`, `search_files`).
7. **`MemCanvas` (Full)** + **5 Single-Component Ablations**:
   - `w/o Structural Linter` (`system_caveat_refs` disabled)
   - `w/o Expansion Hints` (still has conflict-aware `expand_capsule`)
   - `w/o Conflict-Aware Closure` (lexical-only `expand_capsule`)
   - `w/o Session-Aware Hint Suppression` (re-emits hints after expansion)
   - `w/o Typed Edges` (`enable_edges=False`)

---

## 4. Model Backbones & Estimated Budget (\$5–\$10 Total)

- **Primary 3 Families (full suite, disk-cached & resumable)**:
  - `workbuddy/deepseek-v4.1-flash` (DeepSeek)
  - `workbuddy/glm-5.3-flash` (Zhipu GLM)
  - `codex/gpt-6-luna` (OpenAI GPT)
- **Flagship Verification Model (core hard & end-to-end subset)**:
  - `workbuddy/deepseek-v4-pro` (or `codex/gpt-6.1-terra`) — proves gains persist on frontier reasoning models, not only compact/flash tiers.

---

## 5. Four-Phase Execution Roadmap

- **Phase 1 — Core Phenomenon & SOTA Baselines**:
  - Install local lightweight embedding backend (`fastembed` / `BAAI/bge-small-en-v1.5`) and implement `LongContextBackend`, `DenseRAGBackend`, `RAPTORBackend`, and `AMemBackend` under unified `MemoryBackend` + full offline unit tests.
  - Build the **End-to-End Autonomous Authoring (`Agent A → Linter → Agent B`)** harness and run a pilot across the 3 primary models to quantify **Natural LLM Silent Omission Rate** and **Linter Rescue Rate**.
- **Phase 2 — External Public Benchmark (`LongMemEval`) + `SciCanvas-Hard` + Fine-Grained Ablations**:
  - Ingest `LongMemEval` (`knowledge-update` + `multi-session`, 30–50 tasks) into a clean benchmark adapter and evaluate all 7 backends.
  - Build `SciCanvas-Hard` (12–15 diverse 3–4 hop tasks) + **12-topology RQ3** + **5 single-component ablations**, verifying accuracy separation (no ceiling tie!) and statistical significance.
- **Phase 3 — `RealSciCanvas` (40–50 Real arXiv PDFs) + Flagship Model Verification**:
  - Ingest 40–50 real arXiv PDFs across Agent Memory / RAG / Long-Context / Multi-Agent domains with 15–20 verified cross-paper tasks, run full end-to-end comparison + flagship model (`deepseek-v4-pro`) verification.
- **Phase 4 — Camera-Ready LaTeX Submission Package & Figure 1**:
  - Produce compilable ACL/ICML LaTeX project (`paper/main.tex`, `paper/references.bib`, vector PDF figures, two-stage error decomposition plots, and formal proposition proofs).
  - Capture Figure 1 from the Chinese/English Tauri v2 desktop workspace (`workspaces/related_work_arxiv`) and finalize README / artifact evaluation checklist.
