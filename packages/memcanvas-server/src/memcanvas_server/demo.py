"""Interactive Chinese scientific demo seeder so the desktop client opens with a rich canvas."""

from __future__ import annotations

from memcanvas.domain.models import (
    CapsuleContract,
    ContractClaim,
    DocChunk,
    Document,
    NodeViewState,
)
from memcanvas.engine.composition import estimate_tokens
from memcanvas.workspace import MemCanvasWorkspace


def seed_scientific_demo(ws: MemCanvasWorkspace, *, actor_id: str = "human") -> dict[str, str]:
    """Populate a realistic 3-canvas scientific composition workspace if empty."""
    existing = {c.id for c in ws.store.list_canvases()}
    if "comp_retrieval_proposal" in existing:
        return {"status": "already_seeded", "default_canvas_id": "comp_retrieval_proposal"}

    # 1. 源画布 A：稀疏图索引文献专题（内置未披露前提与反驳边）
    c_alg = ws.canvas.create_canvas(
        actor_id,
        "稀疏图索引方法文献调研",
        canvas_id="lit_indexing",
        description="面向多跳科研检索的稀疏图索引算法对比笔记。",
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_alg.id,
        expected_rev=0,
        node_id="n_helios",
        kind="claim",
        title="HeliosIndex 多跳召回率领先",
        content="P-ALG-1 提出 HeliosIndex，在静态引文多跳检索基准上达到 93.4% recall@10。",
        source_ref="P-ALG-1#sec4",
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_alg.id,
        expected_rev=r,
        node_id="n_vortex",
        kind="evidence",
        title="VortexTree 流式增量扩展能力",
        content=(
            "P-ALG-2 报告 VortexTree 在 200k 节点规模下保持 89.1% recall@10，支持 O(log N) "
            "流式增量更新，p99 更新延迟 11ms，显存仅占 14GB VRAM。"
        ),
        source_ref="P-ALG-2#table2",
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_alg.id,
        expected_rev=r,
        node_id="n_helios_caveat",
        kind="evidence",
        title="HeliosIndex 谱重正交化缩放瓶颈",
        content=(
            "P-ALG-3 发现语料超过 8k 节点后，HeliosIndex 必须触发全量 spectral 重正交化，"
            "更新延迟飙升至 4.2s，显存突破 64GB VRAM。"
        ),
        source_ref="P-ALG-3#sec5.2",
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_alg.id,
        expected_rev=r,
        node_id="n_chrono_old",
        kind="claim",
        title="ChronoHash 静态高召回结论（旧）",
        content="早期研究 P-ALG-0 宣称 ChronoHash 在静态引文图上可达 95% recall@10。",
        source_ref="P-ALG-0#sec3",
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_alg.id,
        expected_rev=r,
        node_id="n_chrono_refute",
        kind="evidence",
        title="动态引文漂移下 ChronoHash 被证伪",
        content="P-ALG-4 在流式引文漂移评测中证伪 ChronoHash：recall 骤降至 41%。",
        source_ref="P-ALG-4#sec3.4",
    )
    _, r = ws.canvas.link_nodes_batch(
        actor_id,
        c_alg.id,
        expected_rev=r,
        links=[
            {
                "src_ref": "lit_indexing@HEAD:n_helios_caveat",
                "dst_ref": "lit_indexing@HEAD:n_helios",
                "relation": "qualifies",
                "rationale": "超过 8k 节点后显存突破 64GB VRAM，违反部署上限",
            },
            {
                "src_ref": "lit_indexing@HEAD:n_chrono_refute",
                "dst_ref": "lit_indexing@HEAD:n_chrono_old",
                "relation": "contradicts",
                "rationale": "流式引文漂移下召回率崩塌至 41%",
            },
            {
                "src_ref": "lit_indexing@HEAD:n_vortex",
                "dst_ref": "lit_indexing@HEAD:n_chrono_old",
                "relation": "supersedes",
                "rationale": "动态图场景下由 VortexTree 全面取代",
            },
        ],
    )
    cap_alg, _ = ws.composition.pack_canvas(
        actor_id,
        c_alg.id,
        CapsuleContract(
            purpose="总结稀疏图检索算法的核心召回率指标（未显式披露隐藏前提与证伪边）。",
            key_claims=[
                ContractClaim(
                    statement="HeliosIndex 在静态多跳检索上召回率最高（93.4%）。",
                    evidence_node_ids=["n_helios"],
                ),
                ContractClaim(
                    statement="VortexTree 召回率 89.1%，支持流式增量更新。",
                    evidence_node_ids=["n_vortex"],
                ),
            ],
            exported_node_ids=["n_helios", "n_vortex"],
        ),
        expected_rev=r,
        commit_msg="封装索引方法专题 v1",
    )

    # 2. 源画布 B：部署硬件与基准评测规范
    c_sys = ws.canvas.create_canvas(
        actor_id,
        "部署约束与评测基准规范",
        canvas_id="lit_protocol",
        description="单卡显存/延迟硬约束与时间划分泄漏审计记录。",
    )
    _, rs = ws.canvas.upsert_node(
        actor_id,
        c_sys.id,
        expected_rev=0,
        node_id="n_sla",
        kind="evidence",
        title="24GB VRAM 与 50ms 流式更新硬约束",
        content=(
            "P-SYS-1/2 规定生产科研语料持续增长至 50k–120k 节点，要求单卡 24GB VRAM "
            "上限且流式索引更新 p99 latency 低于 50ms。"
        ),
        source_ref="P-SYS-2#sec3",
    )
    _, rs = ws.canvas.upsert_node(
        actor_id,
        c_sys.id,
        expected_rev=rs,
        node_id="n_kestrel_v1",
        kind="claim",
        title="Kestrel-v1 原始评测划分",
        content="早期论文普遍采用的 Kestrel-v1 时间切分评测协议。",
        source_ref="P-SYS-0#sec1",
    )
    _, rs = ws.canvas.upsert_node(
        actor_id,
        c_sys.id,
        expected_rev=rs,
        node_id="n_kestrel_leak",
        kind="evidence",
        title="Kestrel-v1 模板泄漏审计报告",
        content=(
            "P-SYS-3 证实 Kestrel-v1 存在严重 train/test 模板泄漏，有效评测必须使用 Kestrel-v2。"
        ),
        source_ref="P-SYS-3#sec4.1",
    )
    _, rs = ws.canvas.link_nodes(
        actor_id,
        c_sys.id,
        expected_rev=rs,
        src_ref="lit_protocol@HEAD:n_kestrel_leak",
        dst_ref="lit_protocol@HEAD:n_kestrel_v1",
        relation="contradicts",
        rationale="Kestrel-v1 存在模板泄漏，已废弃并改用 Kestrel-v2",
    )
    cap_sys, _ = ws.composition.pack_canvas(
        actor_id,
        c_sys.id,
        CapsuleContract(
            purpose="记录生产硬件 SLA 约束与基准评测协议。",
            key_claims=[
                ContractClaim(
                    statement="目标语料 50k–120k 流式节点，单卡 24GB VRAM 且 p99 < 50ms。",
                    evidence_node_ids=["n_sla"],
                )
            ],
            exported_node_ids=["n_sla"],
        ),
        expected_rev=rs,
        commit_msg="封装部署与评测规范 v1",
    )

    # 3. 组合主画布：导入两个记忆胶囊并做综合架构决策
    c_prop = ws.canvas.create_canvas(
        actor_id,
        "检索实验设计综合提案",
        canvas_id="comp_retrieval_proposal",
        description="导入「索引方法」与「部署规范」两个记忆胶囊进行跨模块综合设计。",
    )
    _, rp = ws.composition.import_capsule(
        actor_id, c_prop.id, cap_alg.id, expected_rev=0, node_id="imp_indexing"
    )
    _, rp = ws.composition.import_capsule(
        actor_id, c_prop.id, cap_sys.id, expected_rev=rp, node_id="imp_protocol"
    )
    _, rp = ws.canvas.upsert_node(
        actor_id,
        c_prop.id,
        expected_rev=rp,
        node_id="q_design",
        kind="question",
        title="确定检索索引方案与基准划分",
        content=(
            "在 50k–120k 流式节点、24GB VRAM、50ms p99 latency 约束下，"
            "应选择哪种索引算法与 Kestrel 基准划分，并避免泄漏与负迁移？"
        ),
    )
    _, rp = ws.canvas.upsert_node(
        actor_id,
        c_prop.id,
        expected_rev=rp,
        node_id="d_vortex",
        kind="decision",
        title="推荐方案：VortexTree + Kestrel-v2",
        content=(
            "采用 VortexTree（14GB VRAM, 11ms p99）与 Kestrel-v2；排除 HeliosIndex"
            "（超过 8k 节点显存飙至 64GB）与 ChronoHash（动态漂移下已证伪）。"
        ),
    )
    ws.canvas.link_nodes_batch(
        actor_id,
        c_prop.id,
        expected_rev=rp,
        links=[
            {
                "src_ref": "comp_retrieval_proposal@HEAD:q_design",
                "dst_ref": "comp_retrieval_proposal@HEAD:imp_indexing",
                "relation": "depends_on",
                "rationale": "需要检索算法性能与边界证据",
            },
            {
                "src_ref": "comp_retrieval_proposal@HEAD:q_design",
                "dst_ref": "comp_retrieval_proposal@HEAD:imp_protocol",
                "relation": "depends_on",
                "rationale": "需要硬件 SLA 与基准有效性约束",
            },
            {
                "src_ref": "comp_retrieval_proposal@HEAD:d_vortex",
                "dst_ref": "lit_indexing@v1:n_helios_caveat",
                "relation": "cites",
                "rationale": "引用 8k/64GB 瓶颈排除 HeliosIndex",
            },
            {
                "src_ref": "comp_retrieval_proposal@HEAD:d_vortex",
                "dst_ref": "comp_retrieval_proposal@HEAD:q_design",
                "relation": "supports",
                "rationale": "给出满足全部跨模块硬约束的最终决策",
            },
        ],
    )

    initial_layouts = [
        NodeViewState(canvas_id="comp_retrieval_proposal", node_id="imp_indexing", x=60, y=60),
        NodeViewState(canvas_id="comp_retrieval_proposal", node_id="imp_protocol", x=460, y=60),
        NodeViewState(canvas_id="comp_retrieval_proposal", node_id="q_design", x=260, y=310),
        NodeViewState(canvas_id="comp_retrieval_proposal", node_id="d_vortex", x=260, y=520),
        NodeViewState(canvas_id="lit_indexing", node_id="n_helios", x=60, y=60),
        NodeViewState(canvas_id="lit_indexing", node_id="n_helios_caveat", x=60, y=270),
        NodeViewState(canvas_id="lit_indexing", node_id="n_vortex", x=420, y=60),
        NodeViewState(canvas_id="lit_indexing", node_id="n_chrono_old", x=760, y=60),
        NodeViewState(canvas_id="lit_indexing", node_id="n_chrono_refute", x=760, y=270),
        NodeViewState(canvas_id="lit_protocol", node_id="n_sla", x=60, y=80),
        NodeViewState(canvas_id="lit_protocol", node_id="n_kestrel_v1", x=420, y=80),
        NodeViewState(canvas_id="lit_protocol", node_id="n_kestrel_leak", x=420, y=290),
    ]
    for vs in initial_layouts:
        ws.store.upsert_view_state(vs)

    # 4. Seed provenance literature chunks so clicking P-ALG/P-SYS badges opens original text.
    demo_docs = [
        (
            "P-ALG-1",
            "HeliosIndex: Spectral Sparse-Graph Indexing for Multi-Hop Retrieval",
            ["L. Chen", "M. Park"],
            "sec4",
            (
                "Section 4. Main Results: HeliosIndex achieves 93.4% recall@10 on static "
                "multi-hop scientific citation graphs (5k-node benchmark), outperforming BM25 "
                "and flat dense retrieval by +8.2 points."
            ),
        ),
        (
            "P-ALG-2",
            "VortexTree: Logarithmic Streaming Updates for Dynamic Research Graphs",
            ["S. Patel", "Y. Wu"],
            "table2",
            (
                "Table 2. Dynamic Scaling Results: Up to 200k streaming nodes, VortexTree "
                "maintains 89.1% recall@10 with O(log N) incremental inserts, 11ms p99 update "
                "latency, and 14GB single-GPU VRAM footprint."
            ),
        ),
        (
            "P-ALG-3",
            "Spectral Conditioning Bottlenecks in Growing Graph Indexes",
            ["A. Novak", "H. Lin"],
            "sec5.2",
            (
                "Section 5.2 Scalability Limits: Once corpus size exceeds 8,000 nodes under "
                "continuous insertion, HeliosIndex must run full-corpus spectral "
                "re-orthogonalization, spiking p99 latency to 4.2s and VRAM above 64GB."
            ),
        ),
        (
            "P-ALG-4",
            "Stress-Testing Hash-Based Citation Indexes under Temporal Drift",
            ["K. Sato"],
            "sec3.4",
            (
                "Section 3.4 Refutation of ChronoHash: Contrary to static benchmarks (P-ALG-0), "
                "ChronoHash recall collapses from 95.0% to 41.2% under realistic streaming "
                "citation drift. Dynamic workloads should migrate to VortexTree."
            ),
        ),
        (
            "P-SYS-2",
            "Production Hardware SLAs for Local-First Scientific Memory",
            ["Systems Working Group"],
            "sec3",
            (
                "Section 3. Operational Envelope: Production research corpora scale continuously "
                "between 50k and 120k nodes with daily streaming additions. Deployments must fit "
                "within a single 24GB VRAM GPU and sustain <50ms p99 incremental update latency."
            ),
        ),
        (
            "P-SYS-3",
            "Template Leakage Audit of the Kestrel Temporal Benchmark",
            ["R. Gomez", "Z. Zhou"],
            "sec4.1",
            (
                "Section 4.1 Audit Findings: Kestrel-v1 leaks 27% of query templates between "
                "training and test folds, invalidating leaderboard comparisons. All reproducible "
                "evaluations must strictly adopt the leakage-free Kestrel-v2 split."
            ),
        ),
    ]
    for did, title, authors, sec, body in demo_docs:
        ws.store.save_document(
            Document(
                id=did,
                title=title,
                authors=authors,
                source_type="markdown",
                source_uri=f"demo://{did}",
                page_count=1,
            ),
            [
                DocChunk(
                    doc_id=did,
                    chunk_id=sec,
                    page_no=1,
                    section=sec,
                    text=body,
                    token_count=estimate_tokens(body),
                )
            ],
        )

    return {"status": "seeded", "default_canvas_id": "comp_retrieval_proposal"}
