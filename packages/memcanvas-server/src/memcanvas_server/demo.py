"""Interactive Chinese scientific demo seeder so the desktop client opens with a rich canvas."""

from __future__ import annotations

import hashlib
from pathlib import Path

from memcanvas.domain.models import (
    Attachment,
    CapsuleContract,
    ContractCaveat,
    ContractClaim,
    DocChunk,
    Document,
    NodeViewState,
)
from memcanvas.engine.artifacts import compute_code_ref_fingerprint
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


_PLAYER_UI_SVG = """<svg xmlns="http://www.w3.org/2000/svg"
  viewBox="0 0 640 400" width="640" height="400">
  <rect width="640" height="400" rx="16" fill="#F8FAFC"/>
  <rect x="24" y="20" width="592" height="248" rx="14" fill="#0F172A"/>
  <circle cx="320" cy="134" r="32" fill="#FFFFFF" fill-opacity="0.16"/>
  <polygon points="312,120 338,134 312,148" fill="#FFFFFF"/>
  <rect x="44" y="232" width="552" height="6" rx="3" fill="#334155"/>
  <rect x="44" y="232" width="248" height="6" rx="3" fill="#2563EB"/>
  <circle cx="292" cy="235" r="7" fill="#FFFFFF"/>
  <text x="44" y="54" fill="#E2E8F0" font-family="system-ui,sans-serif"
    font-size="14" font-weight="600">Now Playing · 4K HDR Stream (HLS)</text>
  <rect x="520" y="38" width="76" height="24" rx="12" fill="#1E293B"/>
  <text x="536" y="54" fill="#93C5FD" font-family="system-ui,sans-serif"
    font-size="11" font-weight="600">PiP / BG</text>
  <rect x="24" y="286" width="592" height="90" rx="14" fill="#FFFFFF" stroke="#E2E8F0"/>
  <rect x="40" y="302" width="58" height="58" rx="10" fill="#EFF6FF" stroke="#BFDBFE"/>
  <text x="58" y="337" fill="#2563EB" font-family="system-ui,sans-serif" font-size="22">♫</text>
  <text x="114" y="324" fill="#0F172A" font-family="system-ui,sans-serif"
    font-size="15" font-weight="600">Unified Mini-Player · Seamless Audio Handoff</text>
  <text x="114" y="347" fill="#64748B" font-family="system-ui,sans-serif"
    font-size="12">MediaSessionController · Queue 12 tracks · AudioFocus Active</text>
  <rect x="514" y="314" width="84" height="34" rx="17" fill="#0F172A"/>
  <text x="536" y="336" fill="#FFFFFF" font-family="system-ui,sans-serif"
    font-size="12" font-weight="600">Pause</text>
</svg>
"""

_MINI_PLAYER_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<style>
  body {
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, sans-serif;
    background: #f8fafc; color: #0f172a; padding: 16px;
  }
  .card {
    background: #fff; border: 1px solid #e2e8f0; border-radius: 14px;
    padding: 14px; max-width: 420px; margin: 0 auto;
  }
  .badge {
    display: inline-block; font-size: 11px; padding: 2px 8px;
    border-radius: 999px; background: #eff6ff; color: #1d4ed8; font-weight: 600;
  }
  .title { font-size: 15px; font-weight: 600; margin: 8px 0 4px; }
  .sub { font-size: 12px; color: #64748b; margin-bottom: 12px; }
  .controls { display: flex; gap: 8px; align-items: center; }
  button {
    border: 1px solid #e2e8f0; background: #fff; border-radius: 8px;
    padding: 6px 12px; font-size: 12px; cursor: pointer;
  }
  button.primary { background: #0f172a; color: #fff; border-color: #0f172a; }
  .bar {
    height: 6px; background: #e2e8f0; border-radius: 999px;
    overflow: hidden; margin-top: 12px;
  }
  .fill { height: 100%; width: 42%; background: #2563eb; transition: width 0.25s; }
</style>
</head>
<body>
  <div class="card">
    <span class="badge" id="mode">VIDEO + AUDIO</span>
    <div class="title">全局悬浮迷你播控栏（交互原型）</div>
    <div class="sub" id="status">正在播放 · 支持切后台无缝转纯音频续播</div>
    <div class="controls">
      <button class="primary" id="toggle">暂停</button>
      <button id="bg">模拟切后台音频</button>
    </div>
    <div class="bar"><div class="fill" id="fill"></div></div>
  </div>
  <script>
    let playing = true, audioOnly = false;
    const toggle = document.getElementById('toggle');
    const bg = document.getElementById('bg');
    const mode = document.getElementById('mode');
    const status = document.getElementById('status');
    const fill = document.getElementById('fill');
    toggle.onclick = () => {
      playing = !playing;
      toggle.textContent = playing ? '暂停' : '继续播放';
      status.textContent = playing ? '正在播放 · AudioFocus 已持有' : '已暂停 · 释放解码缓冲区';
    };
    bg.onclick = () => {
      audioOnly = !audioOnly;
      mode.textContent = audioOnly ? 'BACKGROUND AUDIO ONLY' : 'VIDEO + AUDIO';
      fill.style.width = audioOnly ? '68%' : '42%';
      status.textContent = audioOnly
        ? '后台音频续播模式 · 视频 Surface 已卸载省电'
        : '前台音视频同步播放';
    };
  </script>
</body>
</html>
"""

_PLAYBACK_CONTROLLER_TS = """export type MediaMode = "video" | "audio_only" | "pip";

export interface PlaybackState {
  trackId: string;
  mode: MediaMode;
  positionMs: number;
  isPlaying: boolean;
  audioFocusHeld: boolean;
}

export class UnifiedPlaybackController {
  private state: PlaybackState;

  constructor(trackId: string) {
    this.state = {
      trackId,
      mode: "video",
      positionMs: 0,
      isPlaying: false,
      audioFocusHeld: false,
    };
  }

  /** Switch seamlessly from foreground video to background audio without dropping playback. */
  enterBackgroundAudio(): PlaybackState {
    this.state = {
      ...this.state,
      mode: "audio_only",
      audioFocusHeld: true,
    };
    return this.state;
  }

  togglePlay(): PlaybackState {
    this.state = {
      ...this.state,
      isPlaying: !this.state.isPlaying,
      audioFocusHeld: !this.state.isPlaying,
    };
    return this.state;
  }
}
"""


def seed_media_app_demo(
    ws: MemCanvasWorkspace,
    workspace_dir: Path,
    *,
    actor_id: str = "human",
) -> dict[str, str]:
    """Populate a multimodal engineering demo (Video + Music App) with UI, HTML, code & repos."""
    existing = {c.id for c in ws.store.list_canvases()}
    if "media_app_arch" in existing:
        return {"status": "already_seeded", "default_canvas_id": "media_app_arch"}

    artifacts_dir = workspace_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    svg_path = artifacts_dir / "player_ui_mockup.svg"
    svg_bytes = _PLAYER_UI_SVG.encode("utf-8")
    svg_path.write_bytes(svg_bytes)
    svg_sha = hashlib.sha256(svg_bytes).hexdigest()

    html_path = artifacts_dir / "mini_player_preview.html"
    html_bytes = _MINI_PLAYER_HTML.encode("utf-8")
    html_path.write_bytes(html_bytes)
    html_sha = hashlib.sha256(html_bytes).hexdigest()

    code_path = artifacts_dir / "playback_controller.ts"
    code_path.write_text(_PLAYBACK_CONTROLLER_TS, encoding="utf-8")
    code_sha, code_excerpt, _ = compute_code_ref_fingerprint(code_path, 1, 36)

    # 1. Sub-canvas: Unified Playback Engine (with UI mockup, code_ref, open-source repo & caveat)
    c_eng = ws.canvas.create_canvas(
        actor_id,
        "统一音视频播放内核",
        canvas_id="media_playback_engine",
        description="视频硬解 + 后台音乐无缝续播内核设计、参照开源库与核心源码映射。",
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_eng.id,
        expected_rev=0,
        node_id="n_ref_media3",
        kind="reference",
        title="开源参照：androidx/media3 (ExoPlayer)",
        content="复用 Media3 的 MediaSession + HLS/DASH 自适应码率管线与锁屏媒体控键集成。",
        progress="verified",
        attachments=[
            Attachment(
                id="att_media3",
                type="repo",
                title="androidx/media3",
                uri="https://github.com/androidx/media3",
                excerpt=(
                    "Android official media playback engine supporting ExoPlayer & MediaSession."
                ),
            )
        ],
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_eng.id,
        expected_rev=r,
        node_id="n_ref_just_audio",
        kind="reference",
        title="开源参照：ryanheise/just_audio",
        content="借鉴其跨平台音频播放队列、无缝切歌（Gapless）与后台 AudioService 架构。",
        progress="verified",
        attachments=[
            Attachment(
                id="att_just_audio",
                type="repo",
                title="ryanheise/just_audio",
                uri="https://github.com/ryanheise/just_audio",
                excerpt=(
                    "Feature-rich audio player with gapless playlists and background audio hooks."
                ),
            )
        ],
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_eng.id,
        expected_rev=r,
        node_id="n_dec_unified_fsm",
        kind="decision",
        title="音视频共用单实例 PlaybackStateMachine",
        content=(
            "不拆两套播放器；通过统一状态机管理视频 Surface 卸载与音频焦点接管，"
            "切后台续播零中断。"
        ),
        progress="verified",
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_eng.id,
        expected_rev=r,
        node_id="n_ev_ios_bg",
        kind="evidence",
        title="约束红线：iOS 后台音频保活策略",
        content=(
            "iOS 切后台超过 30s 若未声明 UIBackgroundModes=audio 并保持 AVAudioSession "
            "活跃会被系统挂起。"
        ),
        source_ref="apple://AVAudioSession#background-modes",
        progress="verified",
    )
    _, r = ws.canvas.upsert_node(
        actor_id,
        c_eng.id,
        expected_rev=r,
        node_id="n_code_controller",
        kind="artifact",
        title="核心源码：UnifiedPlaybackController.ts",
        content="实现前台视频到后台纯音频模式的无缝切换与音频焦点持有状态机。",
        progress="verified",
        attachments=[
            Attachment(
                id="att_ctrl_ts",
                type="code_ref",
                title="playback_controller.ts",
                uri="artifacts/playback_controller.ts",
                mime_type="text/typescript",
                line_start=1,
                line_end=36,
                sha256=code_sha,
                excerpt=code_excerpt,
            )
        ],
    )
    _, r = ws.canvas.link_nodes_batch(
        actor_id,
        c_eng.id,
        expected_rev=r,
        links=[
            {
                "src_ref": "media_playback_engine@HEAD:n_dec_unified_fsm",
                "dst_ref": "media_playback_engine@HEAD:n_ref_media3",
                "relation": "references",
                "rationale": "复用 MediaSession 与自适应流管线设计",
            },
            {
                "src_ref": "media_playback_engine@HEAD:n_dec_unified_fsm",
                "dst_ref": "media_playback_engine@HEAD:n_ref_just_audio",
                "relation": "references",
                "rationale": "借鉴无缝音乐播放队列设计",
            },
            {
                "src_ref": "media_playback_engine@HEAD:n_ev_ios_bg",
                "dst_ref": "media_playback_engine@HEAD:n_dec_unified_fsm",
                "relation": "qualifies",
                "rationale": "必须满足 iOS 后台音频保活与 Surface 释放约束",
            },
            {
                "src_ref": "media_playback_engine@HEAD:n_code_controller",
                "dst_ref": "media_playback_engine@HEAD:n_dec_unified_fsm",
                "relation": "implements",
                "rationale": "状态机核心实现与音频焦点切换逻辑",
            },
        ],
    )
    cap_eng, _ = ws.composition.pack_canvas(
        actor_id,
        c_eng.id,
        CapsuleContract(
            purpose="统一音视频播放内核（已落地状态机源码与 iOS 后台保活约束）",
            key_claims=[
                ContractClaim(
                    statement="单实例状态机统一驱动 4K 视频与后台无断音续播",
                    evidence_node_ids=["n_dec_unified_fsm", "n_code_controller"],
                )
            ],
            caveats_and_assumptions=[
                ContractCaveat(
                    condition="iOS 必须声明 audio 后台模式并在切后台时卸载视频渲染 Surface",
                    source_node_ids=["n_ev_ios_bg"],
                )
            ],
            exported_node_ids=["n_dec_unified_fsm", "n_code_controller"],
        ),
        expected_rev=r,
        commit_msg="pack unified playback engine v1",
    )

    # 2. Top-level Project Architecture Canvas (with progressive milestones v1 -> v2 -> HEAD)
    c_arch = ws.canvas.create_canvas(
        actor_id,
        "视频 + 听歌 App 总架构",
        canvas_id="media_app_arch",
        description="渐进式工程架构总览：顶层模块、UI 原型缩略图、交互原型、源码与子系统胶囊。",
    )
    cap_node, r_a = ws.composition.import_capsule(
        actor_id,
        c_arch.id,
        cap_eng.id,
        expected_rev=0,
        node_id="cap_playback",
    )
    _, r_a = ws.canvas.upsert_node(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        node_id="cap_playback",
        kind="capsule",
        title=cap_node.title,
        content=cap_node.content,
        progress="verified",
        metadata={**cap_node.metadata, "zone": "core", "extension_point": "PlaybackAdapter"},
    )
    _, r_a = ws.canvas.upsert_node(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        node_id="m_ui_layer",
        kind="module",
        title="前端交互层（视频流 + 音乐页）",
        content="统一导航容器、自适应全屏播放器与全局底部悬浮迷你音乐栏（初始骨架）。",
        progress="planned",
        metadata={"zone": "entry"},
    )
    _, r_a = ws.canvas.link_nodes_batch(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        links=[
            {
                "src_ref": "media_app_arch@HEAD:m_ui_layer",
                "dst_ref": "media_app_arch@HEAD:cap_playback",
                "relation": "depends_on",
                "rationale": "UI 层订阅播放内核状态机与进度流",
            },
        ],
    )
    # Milestone v1: M0 Core Skeleton
    _, r_a = ws.canvas.commit_snapshot(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        commit_msg="M0 核心播放骨架",
    )

    # Milestone v2: Upgrade UI layer to building & attach visual/interactive prototypes
    _, r_a = ws.canvas.upsert_node(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        node_id="m_ui_layer",
        kind="module",
        title="前端交互层（视频流 + 音乐页）",
        content="统一导航容器、自适应全屏播放器与全局底部悬浮迷你音乐栏。",
        progress="building",
        metadata={"zone": "entry"},
    )
    _, r_a = ws.canvas.upsert_node(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        node_id="art_player_ui",
        kind="artifact",
        title="界面原型：全屏播放页 + 迷你音乐栏",
        content="主播放器视觉布局与底部全局音频接管条设计稿。",
        progress="verified",
        metadata={"zone": "entry"},
        attachments=[
            Attachment(
                id="att_player_svg",
                type="image",
                title="player_ui_mockup.svg",
                uri="artifacts/player_ui_mockup.svg",
                mime_type="image/svg+xml",
                sha256=svg_sha,
            )
        ],
    )
    _, r_a = ws.canvas.upsert_node(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        node_id="art_mini_html",
        kind="artifact",
        title="可交互原型：悬浮播控栏 HTML",
        content="点击右侧预览可直接测试暂停/恢复与模拟切后台纯音频续播交互。",
        progress="verified",
        metadata={"zone": "entry"},
        attachments=[
            Attachment(
                id="att_mini_html",
                type="html",
                title="mini_player_preview.html",
                uri="artifacts/mini_player_preview.html",
                mime_type="text/html",
                sha256=html_sha,
                excerpt="Interactive HTML prototype for unified video/audio mini-player.",
            )
        ],
    )
    _, r_a = ws.canvas.link_nodes_batch(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        links=[
            {
                "src_ref": "media_app_arch@HEAD:art_player_ui",
                "dst_ref": "media_app_arch@HEAD:m_ui_layer",
                "relation": "implements",
                "rationale": "主播放页与迷你音乐栏视觉界面稿",
            },
            {
                "src_ref": "media_app_arch@HEAD:art_mini_html",
                "dst_ref": "media_app_arch@HEAD:m_ui_layer",
                "relation": "implements",
                "rationale": "可点击交互验证的迷你播控栏原型",
            },
        ],
    )
    # Milestone v2: M1 Interactive Prototype
    _, r_a = ws.canvas.commit_snapshot(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        commit_msg="M1 交互原型闭环",
    )

    # Current HEAD: External cache gateway (planned) + Cross-cutting engineering baseline
    _, r_a = ws.canvas.upsert_node(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        node_id="m_cache_sync",
        kind="module",
        title="离线缓存与媒体源网关",
        content="支持 HLS 分片预加载、音频离线加密存储与播放进度云同步。",
        progress="planned",
        metadata={"zone": "external", "extension_point": "MediaSourcePlugin"},
    )
    _, r_a = ws.canvas.upsert_node(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        node_id="m_crosscut_spec",
        kind="decision",
        title="横切工程基座：埋点、错误码与灰度门禁",
        content="统一播放质量监控指标、错误码分级文案与 A/B 开关规范，保障渐进式上线稳定性。",
        progress="verified",
        metadata={"zone": "crosscutting"},
    )
    _, r_a = ws.canvas.link_nodes_batch(
        actor_id,
        c_arch.id,
        expected_rev=r_a,
        links=[
            {
                "src_ref": "media_app_arch@HEAD:cap_playback",
                "dst_ref": "media_app_arch@HEAD:m_cache_sync",
                "relation": "depends_on",
                "rationale": "播放内核从本地缓存/媒体源拉取 HLS 与音频流",
            },
            {
                "src_ref": "media_app_arch@HEAD:m_crosscut_spec",
                "dst_ref": "media_app_arch@HEAD:cap_playback",
                "relation": "qualifies",
                "rationale": "限定播放内核的埋点 Schema 与错误降级边界",
            },
        ],
    )

    for vs in [
        NodeViewState(canvas_id="media_app_arch", node_id="m_ui_layer", x=40, y=50),
        NodeViewState(canvas_id="media_app_arch", node_id="art_player_ui", x=40, y=240),
        NodeViewState(canvas_id="media_app_arch", node_id="art_mini_html", x=40, y=540),
        NodeViewState(canvas_id="media_app_arch", node_id="cap_playback", x=450, y=140),
        NodeViewState(canvas_id="media_app_arch", node_id="m_cache_sync", x=860, y=140),
        NodeViewState(canvas_id="media_app_arch", node_id="m_crosscut_spec", x=450, y=560),
        NodeViewState(canvas_id="media_playback_engine", node_id="n_ref_media3", x=20, y=30),
        NodeViewState(canvas_id="media_playback_engine", node_id="n_ref_just_audio", x=360, y=30),
        NodeViewState(canvas_id="media_playback_engine", node_id="n_ev_ios_bg", x=700, y=30),
        NodeViewState(canvas_id="media_playback_engine", node_id="n_dec_unified_fsm", x=260, y=250),
        NodeViewState(canvas_id="media_playback_engine", node_id="n_code_controller", x=260, y=460),
    ]:
        ws.store.upsert_view_state(vs)

    return {"status": "seeded", "default_canvas_id": "media_app_arch"}
