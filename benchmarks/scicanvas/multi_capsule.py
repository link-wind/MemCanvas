"""RQ2 Multi-Capsule Selective Expansion Stress Benchmark (10 Capsules / ~130 Papers).

Tests the exact regime where blind full-module expansion (`ModularGraph`) blows token
budgets: a target synthesis canvas mounts 10 historical research capsules (2–3 critical
capsules containing hidden caveats/refutations + 7–8 plausible adjacent-domain capsules),
all using uniform opaque paper IDs (`P-M01-001` .. `P-M10-015`) with zero filename spoilers.
"""

from __future__ import annotations

import random

from memcanvas.domain.models import CapsuleContract, ContractClaim

from benchmarks.scicanvas.generator import _FICTIONAL_SYSTEMS, _replace_paper_ids
from benchmarks.scicanvas.schema import (
    PaperNodeSpec,
    RelationSpec,
    SciCompositionTask,
    TopicSpec,
)
from benchmarks.scicanvas.seed_tasks import (
    build_task_01_retrieval_scale,
    build_task_03_three_topic_distractor,
)

_ADJACENT_DOMAINS: list[tuple[str, str, str, str]] = [
    (
        "mod_viz_layout",
        "Graph Visualization & Force Layout Studies",
        "Survey 2D force-directed and layered graph rendering heuristics for static displays.",
        "evaluates aesthetic edge-crossing minimization in {sys} on static 2D canvas diagrams "
        "without modifying retrieval indexing or runtime VRAM budgets.",
    ),
    (
        "mod_ocr_scans",
        "Historical PDF OCR & Font Recovery",
        "Benchmark optical character recognition accuracy on scanned legacy proceedings.",
        "measures character error rate of {sys} on degraded 1990s PDF scans with multi-column "
        "layouts; unrelated to online index updates or temporal splits.",
    ),
    (
        "mod_bibtex_norm",
        "Bibliographic Metadata & Author Disambiguation",
        "Compare author-name clustering and BibTeX normalization pipelines.",
        "benchmarks surname disambiguation precision in {sys} across conference metadata dumps "
        "using lexical blocking keys.",
    ),
    (
        "mod_syntax_hl",
        "Interactive Markdown & Formula Editor Rendering",
        "Profile KaTeX math typesetting and DOM virtualization latency in desktop editors.",
        "profiles browser repaint frame times for {sys} rendering 500 inline math expressions "
        "in local desktop note editors.",
    ),
    (
        "mod_zip_backup",
        "Workspace Archive Compression & Snapshot Sync",
        "Measure Zstd vs LZ4 compression ratios for offline SQLite workspace backups.",
        "compares cold-archive disk footprints for {sys} across nightly local project backups "
        "under desktop SSD workloads.",
    ),
    (
        "mod_ui_theme",
        "Accessibility Contrast & Typography Guidelines",
        "Document WCAG contrast ratios and readable monospace palettes for technical IDEs.",
        "evaluates reading speed and eye-strain metrics for {sys} dark-mode palettes across "
        "extended literature review sessions.",
    ),
    (
        "mod_export_tex",
        "LaTeX Manuscript Export & Citation Formatting",
        "Catalog ACL/IJCAI/ICML LaTeX template conversion rules from structured notes.",
        "validates BibTeX key escaping and table column alignment in {sys} manuscript exporters "
        "for conference camera-ready pipelines.",
    ),
    (
        "mod_audio_notes",
        "Seminar Audio Transcription & Slide Alignment",
        "Benchmark ASR timestamp alignment between conference talks and slide decks.",
        "measures word error rate of {sys} aligning recorded workshop audio streams with "
        "keynote PDF slide transitions.",
    ),
]


def _make_adjacent_distractor_topic(
    *,
    domain_idx: int,
    n_papers: int,
    module_num: int,
    rng: random.Random,
) -> TopicSpec:
    tid, title, purpose, body_tmpl = _ADJACENT_DOMAINS[domain_idx % len(_ADJACENT_DOMAINS)]
    nodes: list[PaperNodeSpec] = []
    for k in range(1, n_papers + 1):
        sys_name = _FICTIONAL_SYSTEMS[(module_num * 5 + k * 3) % len(_FICTIONAL_SYSTEMS)]
        pid = f"P-M{module_num:02d}-{k:03d}"
        nodes.append(
            PaperNodeSpec(
                node_id=f"n_{pid.lower().replace('-', '_')}",
                kind="evidence" if k % 2 == 1 else "claim",
                title=f"Empirical Study of {sys_name} ({pid})",
                content=f"{pid} " + body_tmpl.format(sys=sys_name),
                source_ref=f"{pid}#sec{(k % 4) + 1}",
            )
        )
    rels: list[RelationSpec] = []
    for i in range(1, len(nodes), 3):
        rels.append(
            RelationSpec(
                src_id=nodes[i].node_id,
                dst_id=nodes[i - 1].node_id,
                relation="supports",
                rationale="Corroborating auxiliary measurement",
            )
        )
    rng.shuffle(nodes)
    lead_node = nodes[0]
    contract = CapsuleContract(
        purpose=purpose,
        key_claims=[
            ContractClaim(
                statement=f"{lead_node.title} summarizes baseline findings for {title}.",
                evidence_node_ids=[lead_node.node_id],
            )
        ],
        exported_node_ids=[lead_node.node_id],
    )
    readme = f"# {title}\nPurpose: {purpose}\n- {lead_node.title} ({lead_node.source_ref})\n"
    return TopicSpec(
        topic_id=tid,
        title=title,
        is_distractor=True,
        nodes=nodes,
        relations=rels,
        initial_pack_contract=contract,
        initial_readme=readme,
    )


def _anonymize_core_topic(
    topic: TopicSpec,
    *,
    module_num: int,
    n_bg: int,
    rng: random.Random,
) -> tuple[TopicSpec, dict[str, str]]:
    copied = topic.model_copy(deep=True)
    bg_nodes: list[PaperNodeSpec] = []
    for i in range(n_bg):
        sys_name = _FICTIONAL_SYSTEMS[(module_num * 11 + i * 3) % len(_FICTIONAL_SYSTEMS)]
        tmp_pid = f"P-TMP{module_num}-{i + 1:03d}"
        bg_nodes.append(
            PaperNodeSpec(
                node_id=f"tmp_{module_num}_{i + 1:03d}",
                kind="evidence" if i % 2 == 0 else "claim",
                title=f"Auxiliary Ablation on {sys_name}",
                content=(
                    f"{tmp_pid} evaluates auxiliary batch settings for {sys_name} on "
                    "offline static corpora with standard lab logging overhead."
                ),
                source_ref=f"{tmp_pid}#sec{(i % 3) + 1}",
            )
        )

    all_nodes = [*copied.nodes, *bg_nodes]
    rng.shuffle(all_nodes)

    pid_map: dict[str, str] = {}
    id_map: dict[str, str] = {}
    for seq_idx, ns in enumerate(all_nodes, start=1):
        old_pid = ns.source_ref.split("#", 1)[0].strip()
        new_pid = f"P-M{module_num:02d}-{seq_idx:03d}"
        pid_map[old_pid] = new_pid
        id_map[ns.node_id] = f"n_{new_pid.lower().replace('-', '_')}"

    remapped_nodes = []
    for ns in all_nodes:
        old_pid, _, anchor = ns.source_ref.partition("#")
        new_pid = pid_map[old_pid.strip()]
        remapped_nodes.append(
            ns.model_copy(
                update={
                    "node_id": id_map[ns.node_id],
                    "content": _replace_paper_ids(ns.content, pid_map),
                    "source_ref": f"{new_pid}#{anchor}" if anchor else new_pid,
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
        for rel in copied.relations
    ]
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


def build_multi_capsule_tasks(
    *,
    total_capsules: int = 10,
    papers_per_distractor: int = 12,
    bg_per_core_topic: int = 8,
    seed: int = 101,
) -> list[SciCompositionTask]:
    """Build 2 high-fan-in multi-capsule composition tasks (10 capsules, ~130 papers each)."""
    rng = random.Random(seed)
    tasks: list[SciCompositionTask] = []

    for base in (build_task_01_retrieval_scale(), build_task_03_three_topic_distractor()):
        core_topics: list[TopicSpec] = []
        full_pid_map: dict[str, str] = {}
        mod_counter = 1
        for topic in base.topics:
            rewritten, pid_map = _anonymize_core_topic(
                topic, module_num=mod_counter, n_bg=bg_per_core_topic, rng=rng
            )
            core_topics.append(rewritten)
            full_pid_map.update(pid_map)
            mod_counter += 1

        n_extra = max(0, total_capsules - len(core_topics))
        distractors = [
            _make_adjacent_distractor_topic(
                domain_idx=i,
                n_papers=papers_per_distractor,
                module_num=mod_counter + i,
                rng=rng,
            )
            for i in range(n_extra)
        ]

        all_topics = [*core_topics, *distractors]
        rng.shuffle(all_topics)

        gt = base.ground_truth.model_copy(deep=True)
        gt.required_citations = [full_pid_map.get(c, c) for c in gt.required_citations]
        gt.forbidden_citations = [full_pid_map.get(c, c) for c in gt.forbidden_citations]
        gt.critical_hidden_sources = [full_pid_map.get(c, c) for c in gt.critical_hidden_sources]

        tasks.append(
            base.model_copy(
                update={
                    "task_id": f"{base.task_id}_cap{total_capsules}",
                    "topics": all_topics,
                    "target_imports": [t.topic_id for t in all_topics],
                    "ground_truth": gt,
                }
            )
        )

    return tasks
