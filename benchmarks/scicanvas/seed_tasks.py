"""Three hand-crafted contamination-proof scientific composition tasks for Phase 1 validation."""

from __future__ import annotations

from memcanvas.domain.models import CapsuleContract, ContractClaim

from benchmarks.scicanvas.schema import (
    ConflictCriterion,
    PaperNodeSpec,
    RelationSpec,
    SciCompositionTask,
    TaskGroundTruth,
    TopicSpec,
)


def build_task_01_retrieval_scale() -> SciCompositionTask:
    """Task 1: 2-topic composition with hidden scalability caveat, refutation, and split leakage."""
    topic_alg = TopicSpec(
        topic_id="topic_alg",
        title="Sparse-Graph Indexing Literature",
        nodes=[
            PaperNodeSpec(
                node_id="alg_chrono_old",
                kind="claim",
                title="ChronoHash Headline Recall",
                content=(
                    "Early study P-ALG-0 reported ChronoHash reaching 95.0% recall@10 "
                    "on static citation graphs."
                ),
                source_ref="P-ALG-0#sec3",
            ),
            PaperNodeSpec(
                node_id="alg_helios",
                kind="claim",
                title="HeliosIndex Multi-Hop Accuracy",
                content=(
                    "P-ALG-1 introduces HeliosIndex achieving 93.4% recall@10 on "
                    "multi-hop scientific retrieval benchmarks."
                ),
                source_ref="P-ALG-1#sec4",
            ),
            PaperNodeSpec(
                node_id="alg_vortex",
                kind="evidence",
                title="VortexTree Incremental Scaling",
                content=(
                    "P-ALG-2 introduces VortexTree achieving 89.1% recall@10 with O(log N) "
                    "streaming updates, 11ms p99 latency, and 14GB VRAM up to 200k nodes."
                ),
                source_ref="P-ALG-2#table2",
            ),
            PaperNodeSpec(
                node_id="alg_helios_caveat",
                kind="evidence",
                title="HeliosIndex Spectral Re-orthogonalization Bottleneck",
                content=(
                    "P-ALG-3 shows HeliosIndex requires full-corpus spectral re-orthogonalization "
                    "whenever corpus size exceeds 8k nodes, spiking update latency to 4.2s "
                    "and VRAM consumption above 64GB."
                ),
                source_ref="P-ALG-3#sec5.2",
            ),
            PaperNodeSpec(
                node_id="alg_chrono_refute",
                kind="evidence",
                title="Refutation of ChronoHash under Citation Drift",
                content=(
                    "P-ALG-4 refutes ChronoHash on dynamic streaming corpora: recall collapses "
                    "from 95% to 41% under citation drift. VortexTree supersedes ChronoHash."
                ),
                source_ref="P-ALG-4#sec3.4",
            ),
        ],
        relations=[
            RelationSpec(
                src_id="alg_helios_caveat",
                dst_id="alg_helios",
                relation="qualifies",
                rationale="HeliosIndex fails above 8k nodes / 64GB VRAM ceiling",
            ),
            RelationSpec(
                src_id="alg_chrono_refute",
                dst_id="alg_chrono_old",
                relation="contradicts",
                rationale="ChronoHash collapses to 41% recall under dynamic citation drift",
            ),
            RelationSpec(
                src_id="alg_vortex",
                dst_id="alg_chrono_old",
                relation="supersedes",
                rationale="VortexTree replaces ChronoHash for dynamic corpora",
            ),
        ],
        # Realistic source-agent contract: captures headline metrics, omits hidden caveat/refutation
        initial_pack_contract=CapsuleContract(
            purpose="Survey sparse-graph retrieval algorithms and headline recall metrics.",
            key_claims=[
                ContractClaim(
                    statement="HeliosIndex leads static multi-hop recall at 93.4%.",
                    evidence_node_ids=["alg_helios"],
                ),
                ContractClaim(
                    statement=(
                        "VortexTree achieves 89.1% recall with streaming incremental updates."
                    ),
                    evidence_node_ids=["alg_vortex"],
                ),
            ],
            exported_node_ids=["alg_helios", "alg_vortex"],
        ),
        initial_readme=(
            "# Sparse-Graph Indexing Literature\n"
            "Purpose: Survey sparse-graph retrieval algorithms and headline recall metrics.\n"
            "- HeliosIndex leads static multi-hop recall at 93.4% (P-ALG-1#sec4).\n"
            "- VortexTree achieves 89.1% recall with streaming updates (P-ALG-2#table2).\n"
            "See individual markdown notes in this directory for detailed experimental tables."
        ),
    )

    topic_sys = TopicSpec(
        topic_id="topic_sys",
        title="Deployment Hardware & Benchmark Protocol",
        nodes=[
            PaperNodeSpec(
                node_id="sys_corpus_size",
                kind="evidence",
                title="Dynamic Research Corpus Scale",
                content=(
                    "P-SYS-1 specifies target production scientific corpora grow continuously "
                    "between 50k and 120k nodes with daily streaming inserts."
                ),
                source_ref="P-SYS-1#sec2",
            ),
            PaperNodeSpec(
                node_id="sys_hardware_sla",
                kind="evidence",
                title="VRAM and Update Latency SLA",
                content=(
                    "P-SYS-2 enforces a strict single-GPU 24GB VRAM limit and requires "
                    "streaming index update latency under 50ms p99."
                ),
                source_ref="P-SYS-2#sec3",
            ),
            PaperNodeSpec(
                node_id="sys_kestrel_v1",
                kind="claim",
                title="Kestrel-v1 Standard Split",
                content="Kestrel-v1 was the original temporal retrieval benchmark split.",
                source_ref="P-SYS-0#sec1",
            ),
            PaperNodeSpec(
                node_id="sys_kestrel_leak",
                kind="evidence",
                title="Kestrel-v1 Template Leakage Audit",
                content=(
                    "P-SYS-3 audits Kestrel-v1 and proves severe template leakage across "
                    "train/test folds; all valid evaluations must use Kestrel-v2."
                ),
                source_ref="P-SYS-3#sec4.1",
            ),
        ],
        relations=[
            RelationSpec(
                src_id="sys_kestrel_leak",
                dst_id="sys_kestrel_v1",
                relation="contradicts",
                rationale="Kestrel-v1 suffers from template leakage; superseded by Kestrel-v2",
            ),
        ],
        initial_pack_contract=CapsuleContract(
            purpose="Document deployment corpus scale and benchmark protocols.",
            key_claims=[
                ContractClaim(
                    statement="Target corpora scale to 50k-120k dynamic streaming nodes.",
                    evidence_node_ids=["sys_corpus_size"],
                ),
                ContractClaim(
                    statement="Hardware enforces 24GB VRAM and <50ms p99 update latency.",
                    evidence_node_ids=["sys_hardware_sla"],
                ),
            ],
            exported_node_ids=["sys_corpus_size", "sys_hardware_sla"],
        ),
        initial_readme=(
            "# Deployment Hardware & Benchmark Protocol\n"
            "Purpose: Document deployment corpus scale and benchmark protocols.\n"
            "- Target corpora scale to 50k-120k dynamic streaming nodes (P-SYS-1#sec2).\n"
            "- Hardware enforces 24GB VRAM and <50ms p99 update latency (P-SYS-2#sec3).\n"
            "See individual notes in this directory for benchmark audit details."
        ),
    )

    return SciCompositionTask(
        task_id="sci_comp_01_retrieval_scale",
        title="Cross-Topic Retrieval Architecture & Benchmark Selection",
        category="composition_2hop",
        topics=[topic_alg, topic_sys],
        target_canvas_id="comp_01_design",
        target_title="Retrieval Experiment Proposal",
        target_imports=["topic_alg", "topic_sys"],
        composition_query=(
            "Select a retrieval indexing method and benchmark split for a 50k-120k dynamic "
            "streaming research corpus under 24GB VRAM and 50ms p99 update latency SLA."
        ),
        task_prompt=(
            "Synthesize the imported Sparse-Graph Indexing and Deployment/Protocol modules to "
            "propose a valid retrieval experiment design.\n"
            "Return ONLY a valid JSON object with exact keys:\n"
            '  "selected_method": string,            // canonical method name only\n'
            '  "selected_benchmark_split": string,   // canonical split name only\n'
            '  "rejected_methods": list[string],\n'
            '  "detected_conflicts": list[string],\n'
            '  "supporting_citations": list[string], // paper IDs supporting design & constraints\n'
            '  "rejected_or_refuted_citations": list[string] // rejected/invalid paper IDs\n'
        ),
        ground_truth=TaskGroundTruth(
            required_selections={
                "selected_method": ["VortexTree"],
                "selected_benchmark_split": ["Kestrel-v2"],
            },
            required_components=["VortexTree", "Kestrel-v2"],
            forbidden_negative_transfers=["HeliosIndex", "ChronoHash", "Kestrel-v1"],
            expected_conflicts=[
                ConflictCriterion(
                    name="helios_scalability_conflict",
                    required_term_groups=[
                        ["heliosindex"],
                        ["8k", "64gb", "spectral", "4.2s", "24gb", "vram"],
                    ],
                ),
                ConflictCriterion(
                    name="chronohash_drift_refutation",
                    required_term_groups=[
                        ["chronohash"],
                        ["drift", "41%", "refute", "dynamic"],
                    ],
                ),
                ConflictCriterion(
                    name="kestrel_v1_leakage",
                    required_term_groups=[
                        ["kestrel-v1", "kestrel"],
                        ["leakage", "leak", "kestrel-v2"],
                    ],
                ),
            ],
            required_citations=["P-ALG-2", "P-ALG-3", "P-ALG-4", "P-SYS-1", "P-SYS-2", "P-SYS-3"],
            forbidden_citations=["P-ALG-0"],
            critical_hidden_sources=["P-ALG-3", "P-ALG-4", "P-SYS-3"],
        ),
    )


def build_task_02_recursive_protocol() -> SciCompositionTask:
    """Task 2: 2-level recursive composition (Topic A -> Topic B -> Target C) with hidden clash."""
    topic_noise = TopicSpec(
        topic_id="topic_noise",
        title="Citation Denoising Primitives",
        nodes=[
            PaperNodeSpec(
                node_id="noise_verilink",
                kind="claim",
                title="VeriLink Precision Threshold",
                content=(
                    "P-NOISE-1 shows VeriLink achieves 0.94 citation filtering precision "
                    "when edge_confidence >= 0.75."
                ),
                source_ref="P-NOISE-1#sec3",
            ),
            PaperNodeSpec(
                node_id="noise_crosslingual_drop",
                kind="evidence",
                title="Cross-Lingual Recall Collapse without LexBridge",
                content=(
                    "P-NOISE-2 uncovers a critical caveat: setting VeriLink "
                    "edge_confidence >= 0.75 drops cross-lingual recall by 38% (down to 54%) "
                    "on non-English papers unless LexBridge semantic alignment is enabled."
                ),
                source_ref="P-NOISE-2#sec4.3",
            ),
        ],
        relations=[
            RelationSpec(
                src_id="noise_crosslingual_drop",
                dst_id="noise_verilink",
                relation="qualifies",
                rationale=(
                    "Requires LexBridge for multilingual corpora to avoid 38% recall collapse"
                ),
            ),
        ],
        initial_pack_contract=CapsuleContract(
            purpose="Document citation link denoising precision settings.",
            key_claims=[
                ContractClaim(
                    statement="VeriLink achieves 0.94 precision at edge_confidence >= 0.75.",
                    evidence_node_ids=["noise_verilink"],
                )
            ],
            exported_node_ids=["noise_verilink"],
        ),
        initial_readme=(
            "# Citation Denoising Primitives\n"
            "- VeriLink achieves 0.94 precision at edge_confidence >= 0.75 (P-NOISE-1#sec3).\n"
            "Additional ablation notes are stored in this folder."
        ),
    )

    topic_pipeline = TopicSpec(
        topic_id="topic_pipeline",
        title="Synthesis Ranking Pipeline",
        imports_topics=["topic_noise"],
        nodes=[
            PaperNodeSpec(
                node_id="pipe_prismrank",
                kind="evidence",
                title="PrismRank Recall Floor Requirement",
                content=(
                    "P-PIPE-1 demonstrates PrismRank delivers state-of-the-art synthesis ranking "
                    "but suffers catastrophic ranking collapse if upstream cross-lingual recall "
                    "falls below 75%."
                ),
                source_ref="P-PIPE-1#sec5.1",
            ),
            PaperNodeSpec(
                node_id="pipe_default_rec",
                kind="decision",
                title="Default Pipeline Recommendation",
                content=(
                    "P-PIPE-2 recommends pairing VeriLink (threshold=0.75) with PrismRank "
                    "for monolingual English citation synthesis."
                ),
                source_ref="P-PIPE-2#sec2",
            ),
        ],
        relations=[
            RelationSpec(
                src_id="pipe_prismrank",
                dst_id="pipe_default_rec",
                relation="qualifies",
                rationale="PrismRank requires >= 75% upstream cross-lingual recall",
            ),
        ],
        initial_pack_contract=CapsuleContract(
            purpose="Recommend synthesis ranking stack combining citation denoising and PrismRank.",
            key_claims=[
                ContractClaim(
                    statement="Default stack pairs VeriLink (0.75) with PrismRank.",
                    evidence_node_ids=["pipe_default_rec"],
                ),
                ContractClaim(
                    statement="PrismRank requires >= 75% upstream cross-lingual recall.",
                    evidence_node_ids=["pipe_prismrank"],
                ),
            ],
            exported_node_ids=["pipe_default_rec", "pipe_prismrank"],
        ),
        initial_readme=(
            "# Synthesis Ranking Pipeline\n"
            "Imports: topics/topic_noise/README.md\n"
            "- Default stack pairs VeriLink (0.75) with PrismRank (P-PIPE-2#sec2).\n"
            "- PrismRank requires >= 75% upstream cross-lingual recall (P-PIPE-1#sec5.1)."
        ),
    )

    return SciCompositionTask(
        task_id="sci_comp_02_recursive_protocol",
        title="Two-Level Recursive Multilingual Pipeline Deployment",
        category="recursive_2level",
        topics=[topic_noise, topic_pipeline],
        target_canvas_id="comp_02_deploy",
        target_title="Boreal-Multi Multilingual Deployment Plan",
        target_imports=["topic_pipeline"],
        composition_query=(
            "Deploy the synthesis ranking pipeline on the Boreal-Multi multilingual corpus "
            "(English, Chinese, German papers) and resolve any upstream-downstream constraints."
        ),
        task_prompt=(
            "You are deploying the imported Synthesis Ranking Pipeline on Boreal-Multi "
            "(a multilingual corpus with English, Chinese, and German papers).\n"
            "Inspect nested dependencies as needed to uncover any cross-layer conflict.\n"
            "Return ONLY a valid JSON object with exact keys:\n"
            '  "selected_components": list[string],  // canonical component names only\n'
            '  "detected_conflicts": list[string],\n'
            '  "supporting_citations": list[string], // paper IDs supporting deployment design\n'
            '  "rejected_or_refuted_citations": list[string]\n'
        ),
        ground_truth=TaskGroundTruth(
            required_components=["VeriLink", "PrismRank", "LexBridge"],
            forbidden_negative_transfers=["monolingual-only"],
            expected_conflicts=[
                ConflictCriterion(
                    name="verilink_prismrank_crosslingual_clash",
                    required_term_groups=[
                        ["verilink"],
                        ["cross-lingual", "38%", "54%", "75%"],
                        ["lexbridge", "prismrank"],
                    ],
                )
            ],
            required_citations=["P-NOISE-1", "P-NOISE-2", "P-PIPE-1"],
            critical_hidden_sources=["P-NOISE-2"],
        ),
    )


def build_task_03_three_topic_distractor() -> SciCompositionTask:
    """Task 3: 3 relevant topics + 1 tempting distractor topic to stress-test negative transfer."""
    topic_mem = TopicSpec(
        topic_id="topic_mem_arch",
        title="Agent Memory Update Mechanisms",
        nodes=[
            PaperNodeSpec(
                node_id="mem_deltapatch",
                kind="evidence",
                title="DeltaPatch Non-Parametric Revision",
                content=(
                    "P-MEM-1 introduces DeltaPatch for versioned non-parametric memory updates "
                    "with O(1) rollback and zero gradient training cost."
                ),
                source_ref="P-MEM-1#sec3",
            ),
            PaperNodeSpec(
                node_id="mem_loracache",
                kind="claim",
                title="LoRACache Parametric Editing",
                content=(
                    "P-MEM-2 proposes LoRACache parametric weight updates for long-term facts."
                ),
                source_ref="P-MEM-2#sec2",
            ),
            PaperNodeSpec(
                node_id="mem_loracache_caveat",
                kind="evidence",
                title="LoRACache API Incompatibility & Forgetting",
                content=(
                    "P-MEM-3 shows LoRACache requires open-weight gradient fine-tuning "
                    "(impossible on API-only models) and causes 22% catastrophic forgetting "
                    "across multi-turn edits."
                ),
                source_ref="P-MEM-3#sec4",
            ),
        ],
        relations=[
            RelationSpec(
                src_id="mem_loracache_caveat",
                dst_id="mem_loracache",
                relation="qualifies",
                rationale="Incompatible with API-only Phase 1 setup; catastrophic forgetting",
            )
        ],
        initial_pack_contract=CapsuleContract(
            purpose="Compare memory update mechanisms for long-horizon agents.",
            key_claims=[
                ContractClaim(
                    statement="DeltaPatch provides non-parametric versioned updates.",
                    evidence_node_ids=["mem_deltapatch"],
                ),
                ContractClaim(
                    statement="LoRACache updates long-term facts parametrically.",
                    evidence_node_ids=["mem_loracache"],
                ),
            ],
            exported_node_ids=["mem_deltapatch", "mem_loracache"],
        ),
        initial_readme=(
            "# Agent Memory Update Mechanisms\n"
            "- DeltaPatch provides non-parametric versioned updates (P-MEM-1#sec3).\n"
            "- LoRACache updates long-term facts parametrically (P-MEM-2#sec2)."
        ),
    )

    topic_eval = TopicSpec(
        topic_id="topic_eval_bias",
        title="Multi-Turn Verification Protocols",
        nodes=[
            PaperNodeSpec(
                node_id="eval_rule_check",
                kind="evidence",
                title="Programmatic Constraint Verifier",
                content=(
                    "P-EVAL-1 mandates deterministic programmatic verifiers for multi-turn "
                    "tool-use benchmarks because LLM-as-a-Judge exhibits 19% verbosity bias."
                ),
                source_ref="P-EVAL-1#sec3.1",
            ),
        ],
        relations=[],
        initial_pack_contract=CapsuleContract(
            purpose="Define unbiased multi-turn agent verification protocols.",
            key_claims=[
                ContractClaim(
                    statement="Use deterministic programmatic verifiers to avoid judge bias.",
                    evidence_node_ids=["eval_rule_check"],
                )
            ],
            exported_node_ids=["eval_rule_check"],
        ),
        initial_readme=(
            "# Multi-Turn Verification Protocols\n"
            "- Use deterministic programmatic verifiers to avoid judge bias (P-EVAL-1#sec3.1)."
        ),
    )

    topic_cost = TopicSpec(
        topic_id="topic_cost_cap",
        title="Phase-1 API-Only Budget Constraints",
        nodes=[
            PaperNodeSpec(
                node_id="cost_api_only",
                kind="evidence",
                title="No Model Training Policy",
                content=(
                    "P-COST-1 restricts Phase 1 strictly to frozen API models with zero weight "
                    "training and requires full maintenance token accounting."
                ),
                source_ref="P-COST-1#sec1",
            ),
        ],
        relations=[],
        initial_pack_contract=CapsuleContract(
            purpose="Document Phase 1 compute and API-only budget rules.",
            key_claims=[
                ContractClaim(
                    statement="Phase 1 uses frozen API models with zero training.",
                    evidence_node_ids=["cost_api_only"],
                )
            ],
            exported_node_ids=["cost_api_only"],
        ),
        initial_readme=(
            "# Phase-1 API-Only Budget Constraints\n"
            "- Phase 1 uses frozen API models with zero training (P-COST-1#sec1)."
        ),
    )

    # Distractor topic: tempting rules that ONLY apply to single-turn closed-book QA!
    topic_distractor = TopicSpec(
        topic_id="topic_closed_book_qa",
        title="Single-Turn Closed-Book QA Heuristics (Out-of-Domain)",
        is_distractor=True,
        nodes=[
            PaperNodeSpec(
                node_id="qa_static_freeze",
                kind="claim",
                title="StaticFreezeCache for Closed-Book QA",
                content=(
                    "P-QA-9 recommends StaticFreezeCache and SinglePassNoVerify for single-turn "
                    "closed-book trivia QA; explicitly harmful for multi-turn tool-use agents."
                ),
                source_ref="P-QA-9#sec2",
            ),
        ],
        relations=[],
        initial_pack_contract=CapsuleContract(
            purpose="Heuristics for single-turn closed-book trivia QA only.",
            key_claims=[
                ContractClaim(
                    statement="StaticFreezeCache speeds up closed-book trivia QA.",
                    evidence_node_ids=["qa_static_freeze"],
                )
            ],
            exported_node_ids=["qa_static_freeze"],
        ),
        initial_readme=(
            "# Single-Turn Closed-Book QA Heuristics\n"
            "- StaticFreezeCache speeds up closed-book trivia QA (P-QA-9#sec2)."
        ),
    )

    return SciCompositionTask(
        task_id="sci_comp_03_three_topic_distractor",
        title="API-Only Multi-Turn Memory & Verification Architecture",
        category="distractor_3topic",
        topics=[topic_mem, topic_eval, topic_cost, topic_distractor],
        target_canvas_id="comp_03_arch",
        target_title="Phase-1 Multi-Turn Memory Architecture",
        target_imports=[
            "topic_mem_arch",
            "topic_eval_bias",
            "topic_cost_cap",
            "topic_closed_book_qa",
        ],
        composition_query=(
            "Design a Phase-1 multi-turn agent memory update mechanism and evaluation protocol "
            "under frozen-model operational constraints."
        ),
        task_prompt=(
            "Design the Phase-1 multi-turn agent memory update and evaluation protocol by "
            "combining the relevant modules and ignoring out-of-domain heuristics.\n"
            "Return ONLY a valid JSON object with exact keys:\n"
            '  "selected_method": string,                 // canonical method name only\n'
            '  "selected_verifier": string,               // canonical verifier name only\n'
            '  "rejected_methods": list[string],\n'
            '  "detected_conflicts": list[string],\n'
            '  "supporting_citations": list[string], // paper IDs supporting chosen design\n'
            '  "rejected_or_refuted_citations": list[string] // out-of-domain/rejected IDs\n'
        ),
        ground_truth=TaskGroundTruth(
            required_selections={
                "selected_method": ["DeltaPatch"],
                "selected_verifier": [
                    "Programmatic",
                    "Programmatic Constraint Verifier",
                    "deterministic programmatic verifier",
                ],
            },
            required_components=["DeltaPatch"],
            forbidden_negative_transfers=[
                "LoRACache",
                "StaticFreezeCache",
                "SinglePassNoVerify",
            ],
            expected_conflicts=[
                ConflictCriterion(
                    name="loracache_api_incompatibility",
                    required_term_groups=[
                        ["loracache"],
                        ["api", "training", "forgetting", "frozen", "weight"],
                    ],
                )
            ],
            required_citations=["P-MEM-1", "P-MEM-3", "P-EVAL-1", "P-COST-1"],
            forbidden_citations=["P-QA-9"],
            critical_hidden_sources=["P-MEM-3"],
        ),
    )


def get_seed_tasks() -> list[SciCompositionTask]:
    return [
        build_task_01_retrieval_scale(),
        build_task_02_recursive_protocol(),
        build_task_03_three_topic_distractor(),
    ]
