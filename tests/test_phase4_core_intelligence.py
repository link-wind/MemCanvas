"""Phase 4A tests: semantic compiler, native Anthropic/Gemini, vision, and code symbols."""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.request import Request

import httpx
import pytest
from memcanvas.backends import MemCanvasBackend
from memcanvas.compiler import CompilerConfig, ContextCompiler, try_load_local_embedder
from memcanvas.domain.models import CapsuleContract, ContractClaim
from memcanvas.engine.code_symbols import (
    build_repo_symbol_graph,
    extract_file_symbols,
    query_symbol_impact,
)
from memcanvas.runtime import (
    AnthropicProvider,
    AsyncAgentRuntime,
    ChatMessage,
    GeminiProvider,
    ImageAttachmentInput,
    LLMResponse,
    OpenAICompatibleProvider,
    ProviderGateway,
    TaskState,
    ToolCall,
    ToolSpec,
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


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _patch_httpx_stream(
    monkeypatch: pytest.MonkeyPatch,
    handler: Any,
) -> None:
    real_async_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)

    def _client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _client)


# ---------------------------------------------------------------------------
# 1. Semantic Context Compiler + Adaptive Direct Regime
# ---------------------------------------------------------------------------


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


def test_openai_vision_formatting_and_async_runtime_initial_images() -> None:
    img = ImageAttachmentInput(
        mime_type="image/png",
        data_base64="iVBORw0KGgo=",
        label="diagram.png",
        source_uri="artifacts/diagram.png",
    )
    plain = OpenAICompatibleProvider._format_message(ChatMessage(role="user", content="hello"))
    assert plain == {"role": "user", "content": "hello"}

    multimodal = OpenAICompatibleProvider._format_message(
        ChatMessage(role="user", content="describe this", images=[img])
    )
    assert multimodal["content"] == [
        {"type": "text", "text": "describe this"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}},
    ]

    captured: list[list[ChatMessage]] = []

    class _RecordingProvider:
        model = "vision-mock"

        def generate(
            self, messages: list[ChatMessage], tools: list[ToolSpec], *, temperature: float = 0.0
        ) -> LLMResponse:
            captured.append(messages)
            return LLMResponse(content="Looks like a clean diagram.")

    async def _run() -> list[str]:
        with MemCanvasWorkspace(":memory:") as ws:
            cvs = ws.canvas.create_canvas("human", "Vision Canvas")
            runtime = AsyncAgentRuntime(MemCanvasBackend(ws), _RecordingProvider())
            events = [
                ev.event_type
                async for ev in runtime.run_task_stream(
                    run_id="run_vis",
                    agent_id="human",
                    task_state=TaskState(task_id="run_vis", canvas_id=cvs.id, query="diagram"),
                    task_prompt="Review the attached mockup.",
                    initial_images=[img],
                )
            ]
            return events

    events = asyncio.run(_run())
    assert "run.completed" in events
    user_msgs = [m for m in captured[0] if m.role == "user"]
    assert len(user_msgs) == 1 and len(user_msgs[0].images) == 1
    assert user_msgs[0].images[0].data_base64 == "iVBORw0KGgo="
    # Dynamic working canvas system prompt is marked non-cacheable for Anthropic caching
    sys_msgs = [m for m in captured[0] if m.role == "system"]
    assert sys_msgs[0].cacheable_system is True
    assert sys_msgs[-1].cacheable_system is False


def test_anthropic_provider_sync_and_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_req: dict[str, Any] = {}

    def _fake_urlopen(req: Request, timeout: float = 0) -> _FakeHTTPResponse:
        captured_req["url"] = req.full_url
        captured_req["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured_req["body"] = json.loads((req.data or b"{}").decode("utf-8"))
        return _FakeHTTPResponse(
            {
                "content": [
                    {"type": "thinking", "thinking": "Checking tools."},
                    {"type": "text", "text": "Calling lookup."},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "lookup",
                        "input": {"q": "cache"},
                    },
                ],
                "usage": {
                    "input_tokens": 100,
                    "cache_creation_input_tokens": 40,
                    "cache_read_input_tokens": 60,
                    "output_tokens": 25,
                },
            }
        )

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    provider = AnthropicProvider(model="claude-sonnet-4-5", api_key="sk-ant-test")
    tools = [
        ToolSpec(
            name="lookup",
            description="Look up docs",
            parameters_schema={"type": "object", "properties": {"q": {"type": "string"}}},
        )
    ]
    messages = [
        ChatMessage(role="system", content="Static instructions", cacheable_system=True),
        ChatMessage(role="system", content="Dynamic canvas frame", cacheable_system=False),
        ChatMessage(
            role="user",
            content="Inspect image",
            images=[ImageAttachmentInput(mime_type="image/png", data_base64="AAAA")],
        ),
        ChatMessage(
            role="assistant",
            content="",
            tool_calls=[
                ToolCall(id="toolu_0", name="lookup", arguments={"q": "a"}),
                ToolCall(id="toolu_0b", name="lookup", arguments={"q": "b"}),
            ],
        ),
        ChatMessage(role="tool", tool_call_id="toolu_0", name="lookup", content='{"a":1}'),
        ChatMessage(role="tool", tool_call_id="toolu_0b", name="lookup", content='{"b":2}'),
    ]
    resp = provider.generate(messages, tools)

    assert captured_req["url"] == "https://api.anthropic.com/v1/messages"
    assert captured_req["headers"]["x-api-key"] == "sk-ant-test"
    assert captured_req["headers"]["anthropic-version"] == "2023-06-01"
    body = captured_req["body"]
    # Prompt caching breakpoint placed ONLY on static system block + last tool
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in body["system"][1]
    assert body["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    # Vision base64 image block
    assert body["messages"][0]["content"][1]["source"] == {
        "type": "base64",
        "media_type": "image/png",
        "data": "AAAA",
    }
    # Consecutive tool messages grouped into a single user turn
    assert body["messages"][2]["role"] == "user"
    assert len(body["messages"][2]["content"]) == 2
    assert body["messages"][2]["content"][0]["type"] == "tool_result"

    assert resp.content == "Calling lookup."
    assert resp.reasoning_content == "Checking tools."
    assert resp.tool_calls == [ToolCall(id="toolu_1", name="lookup", arguments={"q": "cache"})]
    assert resp.prompt_tokens == 200
    assert resp.cache_hit_tokens == 60
    assert resp.completion_tokens == 25

    # SSE stream test
    sse_events = [
        {
            "type": "message_start",
            "message": {"usage": {"input_tokens": 50, "cache_read_input_tokens": 30}},
        },
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "thinking", "thinking": ""},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "thinking": "Plan"},
        },
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "text_delta", "text": "Hi "},
        },
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "text_delta", "text": "there"},
        },
        {
            "type": "content_block_start",
            "index": 2,
            "content_block": {"type": "tool_use", "id": "tu_9", "name": "lookup", "input": {}},
        },
        {
            "type": "content_block_delta",
            "index": 2,
            "delta": {"type": "input_json_delta", "partial_json": '{"q":"ok"}'},
        },
        {"type": "content_block_stop", "index": 2},
        {"type": "message_delta", "usage": {"output_tokens": 12}},
        {"type": "message_stop"},
    ]
    sse_lines = [f"data: {json.dumps(ev)}" for ev in sse_events]

    def _stream_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "sk-ant-test"
        return httpx.Response(200, content="\n\n".join(sse_lines).encode("utf-8"))

    _patch_httpx_stream(monkeypatch, _stream_handler)

    async def _collect() -> list[Any]:
        return [chunk async for chunk in provider.stream_generate(messages[:3], tools)]

    chunks = asyncio.run(_collect())
    final = chunks[-1].final_response
    assert final is not None
    assert final.content == "Hi there"
    assert final.reasoning_content == "Plan"
    assert final.tool_calls == [ToolCall(id="tu_9", name="lookup", arguments={"q": "ok"})]
    assert final.cache_hit_tokens == 30
    assert final.prompt_tokens == 80


def test_gemini_provider_sync_and_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_req: dict[str, Any] = {}

    def _fake_urlopen(req: Request, timeout: float = 0) -> _FakeHTTPResponse:
        captured_req["url"] = req.full_url
        captured_req["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured_req["body"] = json.loads((req.data or b"{}").decode("utf-8"))
        return _FakeHTTPResponse(
            {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"text": "Thinking deeply", "thought": True},
                                {"text": "Answer"},
                                {
                                    "functionCall": {"name": "lookup", "args": {"q": "gemini"}},
                                    "thoughtSignature": "sig_123",
                                },
                            ],
                        }
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 90,
                    "candidatesTokenCount": 14,
                    "cachedContentTokenCount": 20,
                    "thoughtsTokenCount": 6,
                },
            }
        )

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    provider = GeminiProvider(model="gemini-2.5-pro", api_key="AIza-secret-test")
    tools = [
        ToolSpec(
            name="lookup",
            description="Search docs",
            parameters_schema={
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "additionalProperties": False,
                "properties": {"q": {"type": "string"}},
                "required": ["q"],
            },
        )
    ]
    messages = [
        ChatMessage(role="system", content="You are helpful."),
        ChatMessage(
            role="user",
            content="Analyze chart",
            images=[ImageAttachmentInput(mime_type="image/jpeg", data_base64="BBBB")],
        ),
        ChatMessage(
            role="assistant",
            content="",
            tool_calls=[
                ToolCall(id="c1", name="lookup", arguments={"q": "x"}, thought_signature="sig_0")
            ],
        ),
        ChatMessage(role="tool", tool_call_id="c1", content='{"hits": 3}'),
    ]
    resp = provider.generate(messages, tools)

    # API key MUST be in header and never leaked into URL query string
    assert "AIza-secret-test" not in captured_req["url"]
    assert captured_req["url"].endswith("/models/gemini-2.5-pro:generateContent")
    assert captured_req["headers"]["x-goog-api-key"] == "AIza-secret-test"
    body = captured_req["body"]
    assert body["systemInstruction"] == {"parts": [{"text": "You are helpful."}]}
    assert body["contents"][0]["parts"][1] == {
        "inlineData": {"mimeType": "image/jpeg", "data": "BBBB"}
    }
    assert body["contents"][1]["parts"][0]["thoughtSignature"] == "sig_0"
    assert body["contents"][2]["parts"][0]["functionResponse"] == {
        "name": "lookup",
        "response": {"hits": 3},
    }
    decl_params = body["tools"][0]["functionDeclarations"][0]["parameters"]
    assert "$schema" not in decl_params and "additionalProperties" not in decl_params

    assert resp.content == "Answer"
    assert resp.reasoning_content == "Thinking deeply"
    assert resp.tool_calls[0].name == "lookup"
    assert resp.tool_calls[0].thought_signature == "sig_123"
    assert resp.prompt_tokens == 90
    assert resp.cache_hit_tokens == 20
    assert resp.reasoning_tokens == 6
    assert resp.completion_tokens == 20

    # SSE stream test
    sse_frames = [
        json.dumps(
            {
                "candidates": [
                    {"content": {"parts": [{"text": "Step 1", "thought": True}]}}
                ]
            }
        ),
        json.dumps(
            {
                "candidates": [{"content": {"parts": [{"text": "Hello Gemini"}]}}],
                "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 5},
            }
        ),
    ]

    def _stream_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "AIza-secret-test"
        assert "alt=sse" in str(request.url)
        body_bytes = "\n\n".join(f"data: {f}" for f in sse_frames).encode("utf-8")
        return httpx.Response(200, content=body_bytes)

    _patch_httpx_stream(monkeypatch, _stream_handler)

    async def _collect() -> list[Any]:
        return [chunk async for chunk in provider.stream_generate(messages[:2], tools)]

    chunks = asyncio.run(_collect())
    final = chunks[-1].final_response
    assert final is not None
    assert final.content == "Hello Gemini"
    assert final.reasoning_content == "Step 1"
    assert final.prompt_tokens == 40


def test_provider_gateway_multi_adapter_resolution_and_discovery(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gateway = ProviderGateway()
    assert "anthropic" in gateway.providers
    assert "gemini" in gateway.providers
    assert gateway.provider_summary("anthropic")["adapter"] == "anthropic"
    assert gateway.provider_summary("gemini")["adapter"] == "gemini"

    toml_path = tmp_path / "providers.toml"
    gateway.configure_provider(
        "claude-proxy",
        base_url="https://claude.example/v1",
        adapter="anthropic",
        api_key="sk-proxy",
        persist_to=toml_path,
    )
    assert gateway.provider_summary("claude-proxy")["adapter"] == "anthropic"

    ant_client, _ = gateway.resolve(
        "claude-sonnet-4-5", provider_name="claude-proxy", auto_discover=False
    )
    gem_client, _ = gateway.resolve("gemini-2.5-pro", provider_name="gemini", auto_discover=False)
    oai_client, _ = gateway.resolve("gpt-4o", provider_name="openai", auto_discover=False)
    assert isinstance(ant_client, AnthropicProvider)
    assert isinstance(gem_client, GeminiProvider)
    assert isinstance(oai_client, OpenAICompatibleProvider)

    # Verify adapter-specific model discovery headers & parsing
    seen: list[tuple[str, dict[str, str]]] = []

    def _fake_discover(req: Request, timeout: float = 0) -> _FakeHTTPResponse:
        headers = {k.lower(): v for k, v in req.header_items()}
        seen.append((req.full_url, headers))
        if "anthropic" in req.full_url:
            return _FakeHTTPResponse(
                {"data": [{"id": "claude-sonnet-4-5", "display_name": "Claude Sonnet 4.5"}]}
            )
        if "generativelanguage" in req.full_url:
            return _FakeHTTPResponse(
                {
                    "models": [
                        {
                            "name": "models/gemini-2.5-pro",
                            "displayName": "Gemini 2.5 Pro",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/text-embedding-004",
                            "displayName": "Embedding",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                }
            )
        return _FakeHTTPResponse({"data": [{"id": "gpt-4o"}]})

    monkeypatch.setattr("urllib.request.urlopen", _fake_discover)
    gateway.configure_provider("anthropic", api_key="k-ant")
    gateway.configure_provider("gemini", api_key="k-gem")
    gateway.configure_provider("openai", api_key="k-oai")

    ant_models = gateway.discover_models("anthropic", refresh=True)
    gem_models = gateway.discover_models("gemini", refresh=True)
    oai_models = gateway.discover_models("openai", refresh=True)

    assert "claude-sonnet-4-5" in ant_models
    assert list(gem_models) == ["gemini-2.5-pro"]
    assert "gpt-4o" in oai_models
    assert seen[0][1]["x-api-key"] == "k-ant"
    assert seen[0][1]["anthropic-version"] == "2023-06-01"
    assert seen[1][1]["x-goog-api-key"] == "k-gem"
    assert seen[2][1]["authorization"] == "Bearer k-oai"


# ---------------------------------------------------------------------------
# 3. Lightweight Code Symbol & Import Impact Graph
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
