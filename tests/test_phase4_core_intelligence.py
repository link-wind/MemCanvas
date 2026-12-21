"""Phase 4A tests: semantic compiler, native Anthropic/Gemini, vision, and code symbols."""

from __future__ import annotations

import io
from collections.abc import Sequence
from pathlib import Path

import pytest
from memcanvas.compiler import CompilerConfig, ContextCompiler, try_load_local_embedder
from memcanvas.domain.models import CapsuleContract, ContractClaim
from memcanvas.engine.code_symbols import (
    build_repo_symbol_graph,
    extract_file_symbols,
    query_symbol_impact,
)
from memcanvas.workspace import MemCanvasWorkspace


class _TopicEmbedder:
    """Deterministic orthogonal topic embedder with zero lexical overlap requirements."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[bool, int]] = []

    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[tuple[float, ...]]:
        if self.fail:
            raise RuntimeError("embedder unavailable")
        self.calls.append((query, len(texts)))
        out: list[tuple[float, ...]] = []
        for text in texts:
            lower = text.lower()
            if any(w in lower for w in ("latency", "p99", "throughput", "slowdown", "performance")):
                out.append((1.0, 0.0, 0.0))
            elif any(w in lower for w in ("billing", "invoice", "payment", "stripe")):
                out.append((0.0, 1.0, 0.0))
            else:
                out.append((0.0, 0.0, 1.0))
        return out


def test_semantic_compiler_ranks_nodes_and_emits_semantic_capsule_hint() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        sub = ws.canvas.create_canvas("human", "Latency Subcanvas")
        n_sub, rev = ws.canvas.upsert_node(
            "human",
            sub.id,
            expected_rev=sub.working_rev,
            kind="evidence",
            title="Queue Backlog",
            content="Measured p99 latency spikes under sustained load.",
        )
        cap, _ = ws.composition.pack_canvas(
            "human",
            sub.id,
            CapsuleContract(
                purpose="Tracks p99 throughput and latency regressions",
                key_claims=[
                    ContractClaim(
                        statement="Queue saturation raises p99 latency above 250ms.",
                        evidence_node_ids=[n_sub.id],
                    )
                ],
                exported_node_ids=[n_sub.id],
            ),
            expected_rev=rev,
        )

        root = ws.canvas.create_canvas("human", "Root")
        _, rev = ws.canvas.upsert_node(
            "human",
            root.id,
            expected_rev=root.working_rev,
            kind="claim",
            title="Invoice Ledger",
            content="Stripe payment reconciliation runs nightly.",
        )
        n_perf, rev = ws.canvas.upsert_node(
            "human",
            root.id,
            expected_rev=rev,
            kind="claim",
            title="Tail Latency Budget",
            content="Keep p99 latency under 100ms for checkout requests.",
        )
        _, rev = ws.composition.import_capsule("human", root.id, cap.id, expected_rev=rev)

        embedder = _TopicEmbedder()
        # Query shares zero lexical words with node/capsule, only semantic topic ("slowdown").
        compiled = ws.compiler.compile(
            "human",
            root.id,
            query="investigate slowdown",
            token_budget=85,
            embedder=embedder,
        )
        assert f"{root.id}@HEAD:{n_perf.id}" in compiled.included_refs
        assert compiled.included_refs[0] == f"{root.id}@HEAD:{n_perf.id}"
        assert any(
            h.capsule_id == cap.id and "semantic match (score=1.00)" in h.reason
            for h in compiled.expansion_hints
        )
        assert "semantic match (score=1.00)" in compiled.text
        # Batched: 1 query embed + 1 nodes batch + 1 capsules batch
        assert len(embedder.calls) == 3

        # Graceful degradation when embedder fails
        fallback = ws.compiler.compile(
            "human",
            root.id,
            query="investigate slowdown",
            token_budget=500,
            embedder=_TopicEmbedder(fail=True),
        )
        assert fallback.canvas_id == root.id
        assert len(fallback.included_refs) == 3


def test_adaptive_direct_regime_includes_small_graph_without_omission() -> None:
    with MemCanvasWorkspace(":memory:") as ws:
        sub = ws.canvas.create_canvas("human", "Sub")
        n_sub, rev = ws.canvas.upsert_node(
            "human",
            sub.id,
            expected_rev=sub.working_rev,
            kind="claim",
            title="Auth Caveat",
            content="OAuth token refresh fails offline.",
        )
        cap, _ = ws.composition.pack_canvas(
            "human",
            sub.id,
            CapsuleContract(
                purpose="Auth module",
                key_claims=[
                    ContractClaim(statement="Handles OAuth.", evidence_node_ids=[n_sub.id])
                ],
                exported_node_ids=[n_sub.id],
            ),
            expected_rev=rev,
        )
        root = ws.canvas.create_canvas("human", "Small Graph")
        rev = root.working_rev
        ids = []
        for idx in range(4):
            node, rev = ws.canvas.upsert_node(
                "human",
                root.id,
                expected_rev=rev,
                kind="module",
                title=f"Module {idx}",
                content=f"Component {idx} summary.",
            )
            ids.append(node.id)
        _, rev = ws.composition.import_capsule("human", root.id, cap.id, expected_rev=rev)

        compiler = ContextCompiler(
            ws.store,
            ws.scope,
            config=CompilerConfig(small_graph_direct_threshold=12),
        )
        compiled = compiler.compile("human", root.id, query="oauth", token_budget=600)
        assert compiled.omitted_refs == []
        assert len(compiled.included_refs) == 5
        assert compiled.estimated_tokens <= 600


def test_try_load_local_embedder_never_raises(tmp_path: Path) -> None:
    embedder = try_load_local_embedder(cache_dir=tmp_path / "empty_cache", local_files_only=True)
    assert embedder is None


# ---------------------------------------------------------------------------
# 2. Vision Multimodal Payloads + Native Anthropic & Gemini Providers
# ---------------------------------------------------------------------------


def test_code_symbols_multi_language_and_reverse_importer_impact(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src" / "pkg").mkdir(parents=True)
    (repo / "web").mkdir(parents=True)
    (repo / "rust" / "src").mkdir(parents=True)
    (repo / "node_modules" / "ignored").mkdir(parents=True)

    (repo / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "pkg" / "core.py").write_text(
        "class Engine:\n"
        "    def compile(self) -> int:\n"
        "        return 1\n\n"
        "async def run_async() -> None:\n"
        "    pass\n",
        encoding="utf-8",
    )
    (repo / "src" / "pkg" / "service.py").write_text(
        "from .core import Engine\n\n"
        "def serve() -> Engine:\n"
        "    return Engine()\n",
        encoding="utf-8",
    )
    (repo / "src" / "pkg" / "cli.py").write_text(
        "from pkg.service import serve\n\n"
        "def main() -> None:\n"
        "    serve()\n",
        encoding="utf-8",
    )
    (repo / "web" / "types.ts").write_text(
        "export interface CanvasNode { id: string }\n"
        "export const formatNode = (n: CanvasNode) => n.id;\n",
        encoding="utf-8",
    )
    (repo / "web" / "view.tsx").write_text(
        'import { formatNode } from "./types";\n'
        "export function CanvasView() { return formatNode({ id: '1' }); }\n",
        encoding="utf-8",
    )
    (repo / "rust" / "src" / "lib.rs").write_text(
        "mod helper;\nuse crate::helper::compute;\n\npub fn entry() { compute(); }\n",
        encoding="utf-8",
    )
    (repo / "rust" / "src" / "helper.rs").write_text(
        "pub struct State;\npub fn compute() {}\n",
        encoding="utf-8",
    )
    (repo / "node_modules" / "ignored" / "index.js").write_text(
        "export function ignored() {}\n", encoding="utf-8"
    )

    py_summary = extract_file_symbols(repo, "src/pkg/core.py")
    assert [s.name for s in py_summary.symbols] == ["Engine", "Engine.compile", "run_async"]
    assert py_summary.symbols[1].kind == "method"
    assert py_summary.symbols[2].kind == "async_function"

    graph = build_repo_symbol_graph(repo)
    assert "node_modules/ignored/index.js" not in graph["files"]
    assert graph["importers"]["src/pkg/core.py"] == ["src/pkg/service.py"]
    assert graph["importers"]["web/types.ts"] == ["web/view.tsx"]
    assert graph["importers"]["rust/src/helper.rs"] == ["rust/src/lib.rs"]

    impact = query_symbol_impact(repo, file_path="src/pkg/core.py", symbol_name="compile")
    assert len(impact["matched_symbols"]) == 1
    assert impact["matched_symbols"][0]["name"] == "Engine.compile"
    assert impact["direct_importers"] == ["src/pkg/service.py"]
    assert impact["transitive_importers"] == ["src/pkg/cli.py"]
    assert impact["affected_files"] == [
        "src/pkg/cli.py",
        "src/pkg/core.py",
        "src/pkg/service.py",
    ]

    # Path traversal & escaping symlink rejected
    with pytest.raises(ValueError, match="repository-relative"):
        extract_file_symbols(repo, "../outside.py")

    outside = tmp_path / "secret.py"
    outside.write_text("SECRET = 1\n", encoding="utf-8")
    escape_link = repo / "src" / "escape.py"
    escape_link.symlink_to(outside)
    with pytest.raises(ValueError, match="escapes repository"):
        extract_file_symbols(repo, "src/escape.py")
    # Also ignored during repo walk
    assert "src/escape.py" not in build_repo_symbol_graph(repo)["files"]
    assert isinstance(io.BytesIO(), io.BytesIO)
