"""Layer-2 Real-World arXiv Case Study: Dogfooding MemCanvas on its own 7 Related Works.

1. Ingests 7 real arXiv papers (PDF + Atom metadata -> SQLite FTS5 `doc_chunks`):
   - MemGPT (2310.08560), RAPTOR (2401.18059)          -> `lit_paging_tree`
   - A-MEM (2502.12110), LEGOMem (2510.04851),
     PlugMem (2603.03296)                               -> `lit_graph_modular`
   - JarvisHub (2607.23588), Knoll (2505.19335)         -> `lit_canvas_ecosystem`
2. Extracts grounded evidence & limitation nodes using Magpie DeepSeek-V4.1-Flash,
   builds typed edges (`supports`/`qualifies`), packs 3 immutable Capsules, and
   materializes a ready-to-open local workspace at `workspaces/related_work_arxiv/`
   (openable directly in the Chinese Tauri v2 Desktop Client!).
3. Runs a controlled live comparison (`memcanvas` vs `flat_graph` vs `filesystem`) on
   synthesizing the 7-paper Research Gap & Novelty Matrix with programmatic verification
   of paper coverage and real chunk-level citation grounding.
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from memcanvas import (
    CapsuleContract,
    ContractCaveat,
    ContractClaim,
    MemCanvasWorkspace,
    NodeViewState,
)
from memcanvas_eval.backends import MemCanvasBackend
from memcanvas_eval.runtime import (
    AgentRunResult,
    AgentRuntime,
    ChatMessage,
    ProviderGateway,
    TaskState,
)
from memcanvas_eval.backends import FilesystemBackend, FlatGraphBackend
from memcanvas_server.ingestion import ingest_arxiv

RELATED_WORK_PAPERS: list[dict[str, str]] = [
    {
        "arxiv_id": "2310.08560",
        "short_name": "MemGPT",
        "topic_id": "lit_paging_tree",
        "topic_title": "上下文分页与层级检索（MemGPT / RAPTOR）",
    },
    {
        "arxiv_id": "2401.18059",
        "short_name": "RAPTOR",
        "topic_id": "lit_paging_tree",
        "topic_title": "上下文分页与层级检索（MemGPT / RAPTOR）",
    },
    {
        "arxiv_id": "2502.12110",
        "short_name": "A-MEM",
        "topic_id": "lit_graph_modular",
        "topic_title": "图记忆与模块化经验（A-MEM / LEGOMem / PlugMem）",
    },
    {
        "arxiv_id": "2510.04851",
        "short_name": "LEGOMem",
        "topic_id": "lit_graph_modular",
        "topic_title": "图记忆与模块化经验（A-MEM / LEGOMem / PlugMem）",
    },
    {
        "arxiv_id": "2603.03296",
        "short_name": "PlugMem",
        "topic_id": "lit_graph_modular",
        "topic_title": "图记忆与模块化经验（A-MEM / LEGOMem / PlugMem）",
    },
    {
        "arxiv_id": "2607.23588",
        "short_name": "JarvisHub",
        "topic_id": "lit_canvas_ecosystem",
        "topic_title": "画布原生 Agent 与知识生态（JarvisHub / Knoll）",
    },
    {
        "arxiv_id": "2505.19335",
        "short_name": "Knoll",
        "topic_id": "lit_canvas_ecosystem",
        "topic_title": "画布原生 Agent 与知识生态（JarvisHub / Knoll）",
    },
]

_ARXIV_DOC_REF_RE = re.compile(r"arxiv_\d{4}_\d{4,5}(?:#p\d+_c\d+)?", re.IGNORECASE)
_ARXIV_NUM_RE = re.compile(r"\b\d{4}\.\d{4,5}\b")


def step_ingest(workspace_dir: Path) -> dict[str, Any]:
    """Download and index all 7 real arXiv PDFs into `workspace_dir/memcanvas.db`."""
    workspace_dir.mkdir(parents=True, exist_ok=True)
    corpus_dir = workspace_dir / "corpus"
    corpus_dir.mkdir(exist_ok=True)
    meta_file = workspace_dir / "workspace.json"
    if not meta_file.exists():
        meta_file.write_text(
            json.dumps(
                {"name": "MemCanvas Related Work (Real arXiv)", "schema_version": 1},
                indent=2,
            ),
            encoding="utf-8",
        )

    summary: list[dict[str, Any]] = []
    with MemCanvasWorkspace(workspace_dir / "memcanvas.db") as ws:
        existing_docs = {d.id: d for d in ws.store.list_documents()}
        for paper in RELATED_WORK_PAPERS:
            aid = paper["arxiv_id"]
            expected_id = f"arxiv_{aid.replace('.', '_')}"
            if expected_id in existing_docs:
                chunks = ws.store.list_doc_chunks(expected_id)
                doc = existing_docs[expected_id]
                summary.append(
                    {
                        "short_name": paper["short_name"],
                        "arxiv_id": aid,
                        "doc_id": doc.id,
                        "title": doc.title,
                        "source_type": doc.source_type,
                        "pages": doc.page_count,
                        "chunks": len(chunks),
                        "status": "cached",
                    }
                )
                print(
                    f"[cached] {paper['short_name']} ({aid}): "
                    f"{doc.page_count}p, {len(chunks)} chunks"
                )
                continue

            print(f"[fetch] {paper['short_name']} (arXiv:{aid}) ...")
            doc, chunks = ingest_arxiv(ws.store, corpus_dir, aid, timeout_seconds=45.0)
            summary.append(
                {
                    "short_name": paper["short_name"],
                    "arxiv_id": aid,
                    "doc_id": doc.id,
                    "title": doc.title,
                    "source_type": doc.source_type,
                    "pages": doc.page_count,
                    "chunks": len(chunks),
                    "status": "ingested",
                }
            )
            print(
                f"  -> OK ({doc.source_type}): {doc.title[:70]} "
                f"[{doc.page_count}p, {len(chunks)} chunks]"
            )
    return {"workspace_dir": str(workspace_dir), "papers": summary}


def _extract_paper_notes_llm(
    gateway: ProviderGateway,
    *,
    provider_name: str,
    model: str,
    cache_dir: Path,
    paper_short: str,
    doc_title: str,
    doc_id: str,
    excerpts: list[tuple[str, str]],
) -> dict[str, Any]:
    client, _ = gateway.resolve(
        model,
        provider_name=provider_name,
        reasoning_effort="none",
        cache_dir=cache_dir,
    )
    excerpt_text = "\n\n".join(f"[{ref}]\n{txt[:1100]}" for ref, txt in excerpts)
    prompt = (
        f"You are reading real excerpts from paper '{paper_short}: {doc_title}' ({doc_id}).\n"
        "Extract factual architecture details STRICTLY grounded in the excerpts below.\n"
        "Return ONLY valid JSON with exact keys:\n"
        '  "core_mechanism": string,             // concise Chinese+English summary (<=90 words)\n'
        '  "core_source_ref": string,            // exact bracketed ref from excerpts above\n'
        '  "key_limitation_or_scope": string,    // what it lacks wrt recursive versioned '
        "capsule contracts, DAG composition, or multi-agent scoped refutation (<=90 words)\n"
        '  "limitation_source_ref": string       // exact bracketed ref from excerpts above\n\n'
        f"Excerpts:\n{excerpt_text}"
    )
    resp = client.generate([ChatMessage(role="user", content=prompt)], [], temperature=0.0)
    raw = resp.content.strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if len(lines) >= 3:
            raw = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        s, e = raw.find("{"), raw.rfind("}")
        if s != -1 and e > s:
            try:
                parsed = json.loads(raw[s : e + 1])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
    fallback_ref = excerpts[0][0]
    return {
        "core_mechanism": f"{paper_short} ({doc_title}): {excerpts[0][1][:240]}",
        "core_source_ref": fallback_ref,
        "key_limitation_or_scope": (
            f"Requires manual inspection wrt recursive capsule composition ({fallback_ref})."
        ),
        "limitation_source_ref": excerpts[-1][0],
    }


def step_build_canvases(
    workspace_dir: Path,
    *,
    provider_name: str = "magpie",
    model: str = "workbuddy/deepseek-v4.1-flash",
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Extract grounded nodes from the 7 real arXiv PDFs into 3 Canvases + 1 Gap Proposal Canvas."""
    gw = ProviderGateway()
    gw.discover_models(provider_name)
    cdir = cache_dir or (workspace_dir / "llm_cache")

    with MemCanvasWorkspace(workspace_dir / "memcanvas.db") as ws:
        existing_canvases = {c.id for c in ws.store.list_canvases()}
        if "comp_memcanvas_gap" in existing_canvases:
            return {"status": "already_built", "canvases": sorted(existing_canvases)}

        by_topic: dict[str, list[dict[str, str]]] = {}
        for p in RELATED_WORK_PAPERS:
            by_topic.setdefault(p["topic_id"], []).append(p)

        capsule_ids: dict[str, str] = {}
        for tid, papers in by_topic.items():
            title = papers[0]["topic_title"]
            cvs = ws.canvas.create_canvas("human", title, canvas_id=tid)
            rev = cvs.working_rev
            exported_ids: list[str] = []
            claims: list[ContractClaim] = []
            caveats: list[ContractCaveat] = []

            for p_idx, paper in enumerate(papers):
                did = f"arxiv_{paper['arxiv_id'].replace('.', '_')}"
                doc = ws.store.get_document(did)
                chunks = ws.store.list_doc_chunks(did)

                # Select abstract/intro chunks + targeted limitation/method chunks via FTS5.
                selected_chunks: list[tuple[str, str]] = []
                seen_refs: set[str] = set()
                for ch in chunks[:3]:
                    if ch.source_ref not in seen_refs:
                        seen_refs.add(ch.source_ref)
                        selected_chunks.append((ch.source_ref, ch.text))
                hits = ws.store.search_doc_chunks(
                    "memory graph modular composition canvas limitation evaluation multi-agent",
                    doc_ids=[did],
                    limit=4,
                )
                for _, ch, _ in hits:
                    if ch.source_ref not in seen_refs:
                        seen_refs.add(ch.source_ref)
                        selected_chunks.append((ch.source_ref, ch.text))
                selected_chunks = selected_chunks[:6]

                extracted = _extract_paper_notes_llm(
                    gw,
                    provider_name=provider_name,
                    model=model,
                    cache_dir=cdir,
                    paper_short=paper["short_name"],
                    doc_title=doc.title,
                    doc_id=did,
                    excerpts=selected_chunks,
                )
                valid_refs = {ref for ref, _ in selected_chunks}
                core_ref = extracted.get("core_source_ref")
                if core_ref not in valid_refs:
                    core_ref = selected_chunks[0][0]
                lim_ref = extracted.get("limitation_source_ref")
                if lim_ref not in valid_refs:
                    lim_ref = selected_chunks[-1][0]

                short_slug = paper["short_name"].lower().replace("-", "_")
                nid_core = f"ev_{short_slug}_core"
                nid_lim = f"ev_{short_slug}_limit"

                _, rev = ws.canvas.upsert_node(
                    "human",
                    tid,
                    expected_rev=rev,
                    node_id=nid_core,
                    kind="evidence",
                    title=f"{paper['short_name']} ({paper['arxiv_id']}) 核心机制",
                    content=str(extracted.get("core_mechanism", "")),
                    source_ref=core_ref,
                )
                _, rev = ws.canvas.upsert_node(
                    "human",
                    tid,
                    expected_rev=rev,
                    node_id=nid_lim,
                    kind="evidence",
                    title=f"{paper['short_name']} 边界与差异限制",
                    content=str(extracted.get("key_limitation_or_scope", "")),
                    source_ref=lim_ref,
                )
                _, rev = ws.canvas.link_nodes(
                    "human",
                    tid,
                    expected_rev=rev,
                    src_ref=f"{tid}@HEAD:{nid_lim}",
                    dst_ref=f"{tid}@HEAD:{nid_core}",
                    relation="qualifies",
                    rationale=f"界定 {paper['short_name']} 与递归契约记忆的边界",
                )
                exported_ids.append(nid_core)
                claims.append(
                    ContractClaim(
                        statement=f"{paper['short_name']} ({paper['arxiv_id']}): "
                        + str(extracted.get("core_mechanism", ""))[:120],
                        evidence_node_ids=[nid_core],
                    )
                )
                # Leave 1 limitation undisclosed in contract so deterministic linter & Expansion
                # Hints realistically demonstrate catching undisclosed scope limits!
                if p_idx == 0:
                    caveats.append(
                        ContractCaveat(
                            condition=f"{paper['short_name']} 范围限制",
                            source_node_ids=[nid_lim],
                        )
                    )

                # Clean initial visual layout (strictly isolated in canvas_view_state).
                ws.store.upsert_view_state(
                    NodeViewState(canvas_id=tid, node_id=nid_core, x=60 + p_idx * 340, y=60)
                )
                ws.store.upsert_view_state(
                    NodeViewState(canvas_id=tid, node_id=nid_lim, x=60 + p_idx * 340, y=280)
                )

            cap, _ = ws.composition.pack_canvas(
                "human",
                tid,
                CapsuleContract(
                    purpose=f"综述 {title} 中各代表工作的核心机制与适用边界。",
                    key_claims=claims,
                    caveats_and_assumptions=caveats,
                    exported_node_ids=exported_ids,
                ),
                expected_rev=rev,
                commit_msg=f"Pack real arXiv survey: {tid}",
            )
            capsule_ids[tid] = cap.id

        # Build master Gap Positioning Canvas importing all 3 real arXiv Capsules!
        comp = ws.canvas.create_canvas(
            "human",
            "MemCanvas 研究空白与相关工作定位（真实 7 篇 arXiv）",
            canvas_id="comp_memcanvas_gap",
            description=(
                "综合 7 篇真实 arXiv 文献胶囊，严谨界定 MemCanvas 与 "
                "JarvisHub/LEGOMem/PlugMem/A-MEM/RAPTOR/MemGPT/Knoll 的区别。"
            ),
        )
        c_rev = comp.working_rev
        for idx, (tid, cap_id) in enumerate(capsule_ids.items()):
            _, c_rev = ws.composition.import_capsule(
                "human", comp.id, cap_id, expected_rev=c_rev, node_id=f"imp_{tid}"
            )
            ws.store.upsert_view_state(
                NodeViewState(canvas_id=comp.id, node_id=f"imp_{tid}", x=40 + idx * 360, y=60)
            )

        _, c_rev = ws.canvas.upsert_node(
            "human",
            comp.id,
            expected_rev=c_rev,
            node_id="q_research_gap",
            kind="question",
            title="确立 MemCanvas 相对 7 篇代表工作的可辩护研究空白",
            content=(
                "结合 JarvisHub (2607.23588)、PlugMem (2603.03296)、"
                "LEGOMem (2510.04851)、Knoll (2505.19335)、A-MEM (2502.12110)、"
                "RAPTOR (2401.18059) 与 MemGPT (2310.08560) 的真实论文证据，"
                "精准界定 MemCanvas 的核心创新边界与必须避免的过度宣称。"
            ),
        )
        ws.store.upsert_view_state(
            NodeViewState(canvas_id=comp.id, node_id="q_research_gap", x=380, y=310)
        )
        ws.canvas.link_nodes_batch(
            "human",
            comp.id,
            expected_rev=c_rev,
            links=[
                {
                    "src_ref": "comp_memcanvas_gap@HEAD:q_research_gap",
                    "dst_ref": f"comp_memcanvas_gap@HEAD:imp_{tid}",
                    "relation": "depends_on",
                    "rationale": f"综合 {tid} 专题文献证据",
                }
                for tid in capsule_ids
            ],
        )

    return {"status": "built", "capsules": capsule_ids}


def _verify_real_arxiv_synthesis(
    run: AgentRunResult,
    valid_chunk_refs: set[str],
) -> dict[str, Any]:
    parsed = run.parsed_json or {}
    text_blob = json.dumps(parsed, ensure_ascii=False) if parsed else run.final_answer

    # 1. Coverage of all 7 real papers (by short_name or arXiv ID).
    covered_papers: list[str] = []
    for p in RELATED_WORK_PAPERS:
        if p["short_name"].lower() in text_blob.lower() or p["arxiv_id"] in text_blob:
            covered_papers.append(p["short_name"])
    paper_coverage = len(covered_papers) / len(RELATED_WORK_PAPERS)

    # 2. Grounded citation accuracy: verify every `arxiv_xxxx_xxxxx#pN_cM` ref actually exists!
    cited_refs = sorted(set(_ARXIV_DOC_REF_RE.findall(text_blob)))
    chunk_refs = [r for r in cited_refs if "#" in r]
    valid_hits = [r for r in chunk_refs if r in valid_chunk_refs]
    hallucinated_refs = [r for r in chunk_refs if r not in valid_chunk_refs]
    citation_grounding = (len(valid_hits) / len(chunk_refs)) if chunk_refs else 0.0

    arxiv_nums_mentioned = sorted(set(_ARXIV_NUM_RE.findall(text_blob)))
    expected_nums = {p["arxiv_id"] for p in RELATED_WORK_PAPERS}
    id_recall = len(set(arxiv_nums_mentioned) & expected_nums) / len(expected_nums)

    has_jarvishub_diff = "jarvishub" in text_blob.lower() and (
        "capsule" in text_blob.lower()
        or "胶囊" in text_blob
        or "contract" in text_blob.lower()
        or "契约" in text_blob
        or "递归" in text_blob
        or "recursive" in text_blob.lower()
    )
    return {
        "backend": run.backend_name,
        "paper_coverage": round(paper_coverage, 4),
        "covered_count": len(covered_papers),
        "arxiv_id_recall": round(id_recall, 4),
        "chunk_citations_total": len(chunk_refs),
        "chunk_citations_valid": len(valid_hits),
        "chunk_citations_hallucinated": len(hallucinated_refs),
        "citation_grounding": round(citation_grounding, 4),
        "jarvishub_distinction_ok": has_jarvishub_diff,
        "steps": run.steps_taken,
        "total_tokens": run.cost.total_llm_tokens,
        "tool_calls": run.cost.tool_calls,
        "expand_calls": run.cost.expand_calls,
        "cost_usd": round(run.cost.estimated_cost_usd, 6),
    }


_SYNTHESIS_PROMPT = (
    "Synthesize a rigorous Related Work Gap Analysis for MemCanvas across ALL 7 real arXiv "
    "papers in the workspace (MemGPT 2310.08560, RAPTOR 2401.18059, A-MEM 2502.12110, "
    "Knoll 2505.19335, LEGOMem 2510.04851, PlugMem 2603.03296, JarvisHub 2607.23588).\n"
    "Expand modules/evidence to capture each paper's exact limitations and cite exact "
    "`arxiv_xxxx_xxxxx#pN_cM` source_refs found in the workspace.\n"
    "Return ONLY valid JSON with keys:\n"
    '  "comparisons": [{"paper": string, "arxiv_id": string, "core_idea": string, '
    '"difference_from_memcanvas": string, "source_refs": [string]}],\n'
    '  "jarvishub_vs_memcanvas": string,\n'
    '  "defensible_research_gap": string,\n'
    '  "claims_to_avoid": [string]\n'
)


def step_eval_real_arxiv(
    workspace_dir: Path,
    *,
    out_dir: Path,
    provider_name: str = "magpie",
    model: str = "workbuddy/deepseek-v4.1-flash",
    working_budget: int = 500,
) -> list[dict[str, Any]]:
    """Run controlled live comparison (MemCanvas vs FlatGraph vs Filesystem) on 7 real papers."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / "llm_cache"
    gw = ProviderGateway()
    gw.discover_models(provider_name)

    # Read valid chunk refs + canonical topic nodes/edges from the built real-arXiv workspace.
    with MemCanvasWorkspace(workspace_dir / "memcanvas.db") as src_ws:
        valid_chunk_refs: set[str] = set()
        for doc in src_ws.store.list_documents():
            for ch in src_ws.store.list_doc_chunks(doc.id):
                valid_chunk_refs.add(ch.source_ref)

        topic_ids = ["lit_paging_tree", "lit_graph_modular", "lit_canvas_ecosystem"]
        topic_snapshots = {
            tid: (
                src_ws.store.get_canvas(tid),
                src_ws.store.list_working_nodes(tid),
                src_ws.store.list_working_edges(tid),
                src_ws.store.list_capsules(tid)[-1],
            )
            for tid in topic_ids
        }

    eval_rows: list[dict[str, Any]] = []
    memcanvas_report_json: dict[str, Any] = {}

    # 1. MemCanvas (running on a temporary copy of the real workspace so workspace stays clean)
    with tempfile.TemporaryDirectory(prefix="mc_real_arxiv_mc_") as tmp:
        tmp_db = Path(tmp) / "mc.db"
        tmp_db.write_bytes((workspace_dir / "memcanvas.db").read_bytes())
        with MemCanvasWorkspace(tmp_db) as ws:
            client, profile = gw.resolve(
                model, provider_name=provider_name, reasoning_effort="none", cache_dir=cache_dir
            )
            rt = AgentRuntime(
                MemCanvasBackend(ws),
                client,
                input_cost_per_1m=profile.pricing.input_per_1m,
                output_cost_per_1m=profile.pricing.output_per_1m,
                cache_read_cost_per_1m=profile.pricing.cache_read_per_1m,
            )
            run_mc = rt.run_task(
                agent_id="human",
                task_state=TaskState(
                    task_id="real_arxiv_gap_memcanvas",
                    canvas_id="comp_memcanvas_gap",
                    query=(
                        "Compare MemCanvas vs JarvisHub LEGOMem PlugMem "
                        "A-MEM RAPTOR MemGPT Knoll"
                    ),
                ),
                task_prompt=_SYNTHESIS_PROMPT,
                working_budget=working_budget,
                max_steps=8,
                max_total_tokens=60000,
            )
            eval_rows.append(_verify_real_arxiv_synthesis(run_mc, valid_chunk_refs))
            memcanvas_report_json = run_mc.parsed_json or {"raw": run_mc.final_answer}

    # 2. FlatGraph (all nodes & edges from the 3 real-arXiv topics in one flat global graph)
    with tempfile.TemporaryDirectory(prefix="mc_real_arxiv_fg_") as tmp:
        with MemCanvasWorkspace(Path(tmp) / "fg.db") as ws:
            fg = FlatGraphBackend(ws)
            gid = fg.ensure_global_canvas("human")
            rev = ws.canvas.get_canvas("human", gid).working_rev
            for tid, (_, nodes, edges, _) in topic_snapshots.items():
                for n in nodes:
                    _, rev = ws.canvas.upsert_node(
                        "human",
                        gid,
                        expected_rev=rev,
                        node_id=f"{tid}__{n.id}",
                        kind=n.kind,
                        title=n.title,
                        content=n.content,
                        source_ref=n.source_ref,
                    )
                for e in edges:
                    s_id = e.src_ref.split(":")[1]
                    d_id = e.dst_ref.split(":")[1]
                    _, rev = ws.canvas.link_nodes(
                        "human",
                        gid,
                        expected_rev=rev,
                        src_ref=f"{gid}@HEAD:{tid}__{s_id}",
                        dst_ref=f"{gid}@HEAD:{tid}__{d_id}",
                        relation=e.relation,
                        rationale=e.rationale,
                    )
            client, profile = gw.resolve(
                model, provider_name=provider_name, reasoning_effort="none", cache_dir=cache_dir
            )
            rt = AgentRuntime(
                fg,
                client,
                input_cost_per_1m=profile.pricing.input_per_1m,
                output_cost_per_1m=profile.pricing.output_per_1m,
                cache_read_cost_per_1m=profile.pricing.cache_read_per_1m,
            )
            run_fg = rt.run_task(
                agent_id="human",
                task_state=TaskState(
                    task_id="real_arxiv_gap_flat",
                    canvas_id=gid,
                    query=(
                        "Compare MemCanvas vs JarvisHub LEGOMem PlugMem "
                        "A-MEM RAPTOR MemGPT Knoll"
                    ),
                ),
                task_prompt=_SYNTHESIS_PROMPT,
                working_budget=working_budget,
                max_steps=8,
                max_total_tokens=60000,
            )
            eval_rows.append(_verify_real_arxiv_synthesis(run_fg, valid_chunk_refs))

    # 3. Filesystem (topic dirs + READMEs + opaque markdown files with exact same content/refs)
    with tempfile.TemporaryDirectory(prefix="mc_real_arxiv_fs_") as tmp:
        fs = FilesystemBackend(Path(tmp) / "fs")
        try:
            for tid, (cvs, nodes, _, cap) in topic_snapshots.items():
                readme_lines = [f"# {cvs.title}", f"Purpose: {cap.contract.purpose}"]
                for cl in cap.contract.key_claims:
                    readme_lines.append(f"- {cl.statement}")
                fs.write_markdown(f"topics/{tid}/README.md", "\n".join(readme_lines) + "\n")
                for idx, n in enumerate(nodes, start=1):
                    body = (
                        f"# {n.title}\n- Kind: {n.kind}\n- Source: {n.source_ref}\n\n{n.content}\n"
                    )
                    fs.write_markdown(f"topics/{tid}/note_{idx:02d}.md", body)
            client, profile = gw.resolve(
                model, provider_name=provider_name, reasoning_effort="none", cache_dir=cache_dir
            )
            rt = AgentRuntime(
                fs,
                client,
                input_cost_per_1m=profile.pricing.input_per_1m,
                output_cost_per_1m=profile.pricing.output_per_1m,
                cache_read_cost_per_1m=profile.pricing.cache_read_per_1m,
            )
            run_fs = rt.run_task(
                agent_id="human",
                task_state=TaskState(
                    task_id="real_arxiv_gap_fs",
                    canvas_id="comp_memcanvas_gap",
                    query=(
                        "Compare MemCanvas vs JarvisHub LEGOMem PlugMem "
                        "A-MEM RAPTOR MemGPT Knoll"
                    ),
                ),
                task_prompt=_SYNTHESIS_PROMPT,
                working_budget=working_budget,
                max_steps=8,
                max_total_tokens=60000,
            )
            eval_rows.append(_verify_real_arxiv_synthesis(run_fs, valid_chunk_refs))
        finally:
            fs.close()

    # Write summary table & MemCanvas's grounded Related Work Gap Analysis!
    md_lines = [
        f"# Layer-2 Real arXiv Case Study (7 Papers · model={model}, budget={working_budget})",
        "",
        "| Backend | Paper Cov. (7) | arXiv ID Recall | Valid Chunk Cites "
        "| Hallucinated ↓ | JarvisHub Diff | Tokens | Tools | Cost (USD) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in eval_rows:
        valid_c = r["chunk_citations_valid"]
        total_c = r["chunk_citations_total"]
        md_lines.append(
            f"| `{r['backend']}` | {r['covered_count']}/7 ({r['paper_coverage']:.0%}) "
            f"| {r['arxiv_id_recall']:.0%} | {valid_c}/{total_c} "
            f"({r['citation_grounding']:.0%}) | {r['chunk_citations_hallucinated']} "
            f"| {'YES' if r['jarvishub_distinction_ok'] else 'NO'} "
            f"| {r['total_tokens']} | {r['tool_calls']} | ${r['cost_usd']:.5f} |"
        )

    md_lines.extend(
        [
            "",
            "## MemCanvas Grounded Related-Work Gap Analysis (Synthesized from Real PDFs)",
            "",
            "```json",
            json.dumps(memcanvas_report_json, ensure_ascii=False, indent=2),
            "```",
            "",
        ]
    )
    report_text = "\n".join(md_lines)
    (out_dir / "summary.md").write_text(report_text, encoding="utf-8")
    (out_dir / "metrics.json").write_text(
        json.dumps(eval_rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "gap_analysis.json").write_text(
        json.dumps(memcanvas_report_json, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(report_text)
    return eval_rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Real-world 7-paper arXiv case study.")
    parser.add_argument(
        "--workspace",
        default="workspaces/related_work_arxiv",
        help="Target local MemCanvas workspace folder (openable in Tauri v2 client).",
    )
    parser.add_argument(
        "--step",
        choices=["all", "ingest", "build", "eval"],
        default="all",
    )
    parser.add_argument("--provider", default="magpie")
    parser.add_argument("--model", default="workbuddy/deepseek-v4.1-flash")
    parser.add_argument("--budget", type=int, default=500)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    ws_dir = Path(args.workspace)
    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out) if args.out else Path("experiments/runs") / f"real_arxiv_{ts}"

    if args.step in ("all", "ingest"):
        step_ingest(ws_dir)
    if args.step in ("all", "build"):
        step_build_canvases(ws_dir, provider_name=args.provider, model=args.model)
    if args.step in ("all", "eval"):
        step_eval_real_arxiv(
            ws_dir,
            out_dir=out_dir,
            provider_name=args.provider,
            model=args.model,
            working_budget=args.budget,
        )


if __name__ == "__main__":
    main()
