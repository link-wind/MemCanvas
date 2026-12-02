"""Parameterized SciCanvas-Bench scaling generator.

Scales seed composition tasks to realistic multi-topic literature sizes (e.g., 10 / 40 / 95+
papers) with opaque paper IDs, neutral scientific titles, shuffled insertion order, and
lexically realistic background papers so brute-force full-corpus reading is impossible.
"""

from __future__ import annotations

import random
import re

from benchmarks.scicanvas.schema import (
    PaperNodeSpec,
    RelationSpec,
    SciCompositionTask,
    TopicSpec,
)
from benchmarks.scicanvas.seed_tasks import get_seed_tasks

_FICTIONAL_SYSTEMS = [
    "QuasarTrie",
    "StrataGraph",
    "NebulaCache",
    "CobaltRank",
    "BerylHash",
    "OpalFilter",
    "ZephyrIndex",
    "MeridianTree",
    "PulseSketch",
    "VertexFold",
    "LumenPool",
    "CinderLink",
    "AtlasSketch",
    "TundraGrid",
    "FjordRank",
    "CalypsoStore",
    "SaffronGraph",
    "ObsidianMap",
    "QuartzShard",
    "BasaltIndex",
    "GarnetFlow",
    "AmberLattice",
    "NickelTree",
    "TopazLink",
    "OnyxVector",
    "VelvetGraph",
    "SpruceRank",
    "PrismVault",
    "CanyonTrie",
    "HarborCache",
]

_TOPIC_TEMPLATES: dict[str, list[tuple[str, str]]] = {
    "topic_alg": [
        (
            "Batch Quantization Ablation for {sys}",
            (
                "{pid} benchmarks {sys} using 8-bit residual quantization on synthetic citation "
                "graphs (2k-6k nodes), reporting 81.4% recall@10 with 19ms query latency and "
                "moderate batch rebuild overhead under offline static workloads."
            ),
        ),
        (
            "Degree-Balanced Partitioning in {sys}",
            (
                "{pid} evaluates degree-balanced graph sharding for {sys} across medium static "
                "corpora, measuring 79.8% recall@10 and 9.2GB memory footprint on auxiliary "
                "citation subgraphs without streaming drift."
            ),
        ),
        (
            "Hierarchical Neighbor Compression with {sys}",
            (
                "{pid} studies compressed adjacency lists in {sys}, achieving 1.7x storage "
                "reduction at 77.5% recall@10 on archival snapshot benchmarks."
            ),
        ),
    ],
    "topic_sys": [
        (
            "Telemetry Logging Overhead in {sys}",
            (
                "{pid} profiles disk I/O and WAL flush intervals for {sys} deployments, finding "
                "async checkpointing adds <2.1ms median latency under standard lab workloads."
            ),
        ),
        (
            "Cold-Start Snapshot Serialization for {sys}",
            (
                "{pid} compares binary vs JSONL checkpoint loading for {sys} on 16GB workstations, "
                "showing binary snapshots cut startup latency by 34% without affecting metrics."
            ),
        ),
        (
            "Benchmark Seed Variance Analysis using {sys}",
            (
                "{pid} measures bootstrap confidence intervals across 5 random seeds for {sys} "
                "reporting +/-1.2% recall variance on balanced academic corpora."
            ),
        ),
    ],
    "topic_noise": [
        (
            "Lexical Normalization Sensitivity in {sys}",
            (
                "{pid} analyzes punctuation stripping and Unicode folding in {sys} citation "
                "matchers, showing 0.02 precision gain on noisy OCR metadata."
            ),
        ),
        (
            "Duplicate DOI Resolution via {sys}",
            (
                "{pid} benchmarks fuzzy title deduplication in {sys} over preprint mirrors, "
                "achieving 0.91 F1 on English-only bibliographic dumps."
            ),
        ),
    ],
    "topic_pipeline": [
        (
            "Stage-Wise Latency Profiling of {sys}",
            (
                "{pid} measures per-stage pipeline queuing delay when inserting {sys} into "
                "batch document synthesis workflows, keeping end-to-end throughput stable."
            ),
        ),
        (
            "Score Calibration Curves for {sys}",
            (
                "{pid} evaluates temperature scaling on {sys} ranking scores, reducing ECE "
                "from 0.08 to 0.03 on monolingual survey benchmarks."
            ),
        ),
    ],
    "topic_mem_arch": [
        (
            "Eviction Policy Comparison in {sys}",
            (
                "{pid} compares LRU vs LFU working-set eviction in {sys} memory caches over "
                "short synthetic dialogues, observing 4% hit-rate improvement for LFU."
            ),
        ),
        (
            "Compression Ratio Tradeoffs for {sys}",
            (
                "{pid} evaluates extractive summary pruning in {sys} over single-session QA logs, "
                "cutting prompt length by 28% with minor recall variation."
            ),
        ),
    ],
    "topic_eval_bias": [
        (
            "Prompt Ordering Sensitivity in {sys}",
            (
                "{pid} studies position bias when presenting rubric options in {sys} evaluation "
                "harnesses, recommending randomized presentation order across trials."
            ),
        ),
        (
            "Inter-Annotator Agreement Study on {sys}",
            (
                "{pid} reports Cohen's kappa of 0.84 for human spot-checks on {sys} technical "
                "rubrics across 40 sampled synthesis reports."
            ),
        ),
    ],
    "topic_cost_cap": [
        (
            "Prompt Caching Economics for {sys}",
            (
                "{pid} models API cost curves for {sys} prefix-cached prompts, showing stable "
                "system preambles reduce repeated input billing by 45%."
            ),
        ),
        (
            "Batch Concurrency Throttling in {sys}",
            (
                "{pid} characterizes exponential backoff jitter for {sys} API workers under "
                "60 RPM rate limits, eliminating timeout cascades."
            ),
        ),
    ],
    "topic_closed_book_qa": [
        (
            "Single-Turn Trivia Decoding with {sys}",
            (
                "{pid} explores greedy decoding temperature schedules for {sys} on static "
                "single-turn trivia benchmarks unrelated to multi-turn tool execution."
            ),
        ),
    ],
}

# Neutral academic titles replacing spoiler-like seed titles when opaque_ids=True.
_NEUTRAL_TITLES: dict[str, str] = {
    "alg_helios_caveat": "Spectral Conditioning Behavior of HeliosIndex on Growing Graphs",
    "alg_chrono_refute": "Dynamic Citation Drift Analysis of Hash-Based Graph Indexes",
    "sys_kestrel_leak": "Cross-Fold Template Overlap Audit of Kestrel Splits",
    "noise_crosslingual_drop": "Cross-Lingual Recall Sensitivity under High Confidence Thresholds",
    "mem_loracache_caveat": "Weight-Update Constraints and Multi-Turn Retention in LoRACache",
}


def _replace_paper_ids(text: str, pid_map: dict[str, str]) -> str:
    if not pid_map:
        return text
    # Replace longest IDs first with word boundaries so substrings never collide.
    ordered = sorted(pid_map.keys(), key=len, reverse=True)
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(k) for k in ordered) + r")\b")
    return pattern.sub(lambda m: pid_map[m.group(0)], text)


def _rewrite_topic_opaque(
    topic: TopicSpec,
    *,
    n_background: int,
    rng: random.Random,
    topic_idx: int,
    neutralize_titles: bool,
) -> tuple[TopicSpec, dict[str, str]]:
    copied = topic.model_copy(deep=True)

    # Neutralize spoiler titles on core nodes so neither filenames nor titles leak answers.
    if neutralize_titles:
        for ns in copied.nodes:
            if ns.node_id in _NEUTRAL_TITLES:
                ns.title = _NEUTRAL_TITLES[ns.node_id]

    # Generate realistic background papers with overlapping domain terminology.
    templates = _TOPIC_TEMPLATES.get(
        copied.topic_id,
        [
            (
                "Empirical Study of {sys} in Scientific Synthesis",
                "{pid} reports auxiliary measurements for {sys} on static baseline tasks.",
            )
        ],
    )
    bg_nodes: list[PaperNodeSpec] = []
    for i in range(n_background):
        sys_name = _FICTIONAL_SYSTEMS[(topic_idx * 7 + i * 3) % len(_FICTIONAL_SYSTEMS)]
        temp_pid = f"P-TMP{topic_idx + 1}-{i + 1:03d}"
        tmpl_title, tmpl_body = templates[i % len(templates)]
        bg_nodes.append(
            PaperNodeSpec(
                node_id=f"tmp_{topic_idx + 1}_{i + 1:03d}",
                kind="evidence" if i % 2 == 0 else "claim",
                title=tmpl_title.format(sys=sys_name, pid=temp_pid),
                content=tmpl_body.format(sys=sys_name, pid=temp_pid),
                source_ref=f"{temp_pid}#sec{(i % 4) + 1}",
            )
        )

    # Add realistic background graph edges (never touching core ground-truth claims).
    bg_rels: list[RelationSpec] = []
    for i in range(1, len(bg_nodes)):
        if i % 3 == 0:
            bg_rels.append(
                RelationSpec(
                    src_id=bg_nodes[i].node_id,
                    dst_id=bg_nodes[i - 1].node_id,
                    relation="supports" if i % 2 == 0 else "cites",
                    rationale="Auxiliary empirical cross-reference",
                )
            )

    all_nodes = [*copied.nodes, *bg_nodes]
    rng.shuffle(all_nodes)

    # Assign uniform sequential paper IDs (P-T1-001 .. P-T1-033) to ALL papers
    # so core and background papers are completely indistinguishable by ID or filename.
    pid_map: dict[str, str] = {}
    id_map: dict[str, str] = {}
    for seq_idx, ns in enumerate(all_nodes, start=1):
        old_pid = ns.source_ref.split("#", 1)[0].strip()
        new_pid = f"P-T{topic_idx + 1}-{seq_idx:03d}"
        pid_map[old_pid] = new_pid
        id_map[ns.node_id] = f"n_{new_pid.lower().replace('-', '_')}"

    remapped_nodes: list[PaperNodeSpec] = []
    for ns in all_nodes:
        old_pid, _, anchor = ns.source_ref.partition("#")
        new_pid = pid_map[old_pid.strip()]
        new_source_ref = f"{new_pid}#{anchor}" if anchor else new_pid
        remapped_nodes.append(
            ns.model_copy(
                update={
                    "node_id": id_map[ns.node_id],
                    "content": _replace_paper_ids(ns.content, pid_map),
                    "source_ref": new_source_ref,
                }
            )
        )

    remapped_rels = [
        rel.model_copy(
            update={
                "src_id": id_map[rel.src_id],
                "dst_id": id_map[rel.dst_id],
                "rationale": _replace_paper_ids(rel.rationale, pid_map),
            }
        )
        for rel in [*copied.relations, *bg_rels]
    ]

    # Remap initial_pack_contract node IDs and initial_readme citations cleanly.
    contract = copied.initial_pack_contract.model_copy(deep=True)
    contract.exported_node_ids = [id_map[nid] for nid in contract.exported_node_ids]
    for claim in contract.key_claims:
        claim.evidence_node_ids = [id_map[nid] for nid in claim.evidence_node_ids]
    for cav in contract.caveats_and_assumptions:
        cav.source_node_ids = [id_map[nid] for nid in cav.source_node_ids]

    copied.nodes = remapped_nodes
    copied.relations = remapped_rels
    copied.initial_pack_contract = contract
    copied.initial_readme = _replace_paper_ids(copied.initial_readme, pid_map)
    return copied, pid_map


def build_scaled_tasks(
    *,
    n_background_per_topic: int = 0,
    seed: int = 42,
    opaque_ids: bool = True,
) -> list[SciCompositionTask]:
    """Return the 3 scientific composition tasks scaled by `n_background_per_topic`."""
    rng = random.Random(seed)
    base_tasks = get_seed_tasks()
    scaled: list[SciCompositionTask] = []

    for task in base_tasks:
        full_pid_map: dict[str, str] = {}
        new_topics: list[TopicSpec] = []
        for t_idx, topic in enumerate(task.topics):
            if opaque_ids or n_background_per_topic > 0:
                rewritten, pid_map = _rewrite_topic_opaque(
                    topic,
                    n_background=n_background_per_topic,
                    rng=rng,
                    topic_idx=t_idx,
                    neutralize_titles=opaque_ids,
                )
                new_topics.append(rewritten)
                full_pid_map.update(pid_map)
            else:
                new_topics.append(topic)

        gt = task.ground_truth.model_copy(deep=True)
        if full_pid_map:
            gt.required_citations = [full_pid_map.get(c, c) for c in gt.required_citations]
            gt.forbidden_citations = [full_pid_map.get(c, c) for c in gt.forbidden_citations]
            gt.critical_hidden_sources = [
                full_pid_map.get(c, c) for c in gt.critical_hidden_sources
            ]

        suffix = f"_bg{n_background_per_topic}" if n_background_per_topic > 0 else ""
        scaled.append(
            task.model_copy(
                update={
                    "task_id": f"{task.task_id}{suffix}",
                    "topics": new_topics,
                    "ground_truth": gt,
                }
            )
        )
    return scaled
