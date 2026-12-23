"""Offline tests for the official LongMemEval adapter."""

# ruff: noqa: E402

from __future__ import annotations

import io
import json
from collections import Counter
from dataclasses import asdict, replace
from typing import Any

import pytest
from memcanvas.domain.models import NodeRef
from memcanvas_eval.runtime import (
    ChatMessage,
    CostTracker,
    LLMResponse,
    ModelPricing,
    TaskState,
    ToolSpec,
)
from memcanvas_eval.runtime.gateway import ModelProfile

pytest.importorskip("sklearn", reason="LongMemEval requires the research group")

from benchmarks.longmemeval import loader
from benchmarks.longmemeval.evaluator import (
    LONGMEMEVAL_SYSTEM_PROMPT,
    judge_longmemeval_answer,
    memory_for_longmemeval,
    score_answer_deterministic,
)
from experiments import run_longmemeval
from experiments.autonomous_authoring import COMPOSER, COMPOSITION_CANVAS
from experiments.run_autonomous import STANDARD_BACKENDS, ReadOnlyMemory

RAW_IDS = ("answer_latest", "raw_tie_a", "raw_old", "answer_tie_b", "raw_filler", "raw_extra")
OLD = "Our charity marathon training record tracks mileage, tempo, elevation, pacing, and laps."
NEW = f"Currently my time is 25.5 minutes. {OLD}"


def _raw_task(question_type: str, answer: str | float) -> dict[str, Any]:
    dates = ("06", "02", "01", "02", "04", "05")
    texts = (NEW, "A trip to Paris.", OLD, "A trip to Rome.", "A sketchbook.", "A cup of tea.")
    return {
        "question_id": f"test-{question_type}",
        "question_type": question_type,
        "question": f"Held-out {question_type} question?",
        "answer": answer,
        "question_date": "2023/06/08 (Thu) 01:00",
        "haystack_dates": [f"2023/06/{day} (Mon) 01:00" for day in dates],
        "haystack_session_ids": list(RAW_IDS),
        "haystack_sessions": [
            [{"role": "user", "content": text, "has_answer": session_id.startswith("answer_")}]
            for text, session_id in zip(texts, RAW_IDS, strict=True)
        ],
        "answer_session_ids": [RAW_IDS[0], RAW_IDS[3]],
    }


@pytest.fixture
def cache(tmp_path):
    rows = [_raw_task("knowledge-update", 25.5), _raw_task("multi-session", "Paris and Rome")]
    (tmp_path / loader.DATASET_FILES["s"]).write_text(json.dumps(rows), encoding="utf-8")
    return tmp_path


@pytest.fixture
def tasks(cache):
    return loader.load_longmemeval_tasks(cache, limit=2, allow_download=False)


def _assert_clean(text: str) -> None:
    assert "has_answer" not in text
    assert not any(original_id in text for original_id in RAW_IDS)


def test_loader_remaps_stably_and_preserves_turns(tasks):
    update, multi = tasks
    assert update.answer == "25.5"
    assert multi.answer == "Paris and Rome"
    assert [session.opaque_id for session in update.sessions] == [f"S-{n:03d}" for n in range(1, 7)]
    assert update.answer_opaque_ids == ("S-003", "S-006")
    assert [session.turns[0]["content"] for session in update.sessions[:3]] == [
        OLD,
        "A trip to Paris.",
        "A trip to Rome.",
    ]
    assert all(
        set(turn) == {"role", "content"} for session in update.sessions for turn in session.turns
    )
    for task in tasks:
        assert [chunk.doc_id for chunk in task.chunks] == [s.opaque_id for s in task.sessions]
        assert all(chunk.chunk_id == "c1" for chunk in task.chunks)
        _assert_clean(json.dumps(asdict(task), default=lambda chunk: chunk.model_dump()))


def test_chunk_window_retains_oversized_turns_and_whitespace():
    text = "  " + "word  \n" * 80 + "X" * 400 + "\n end "
    session = loader.LongMemEvalSession(
        "S-001", "2023/06/01 (Thu) 01:00", ({"role": "assistant", "content": text},)
    )
    chunks = loader.session_to_chunks(session, max_chars=116)
    assert all(len(chunk.text) <= 116 for chunk in chunks)
    assert [chunk.chunk_id for chunk in chunks] == [f"c{n}" for n in range(1, len(chunks) + 1)]
    assert "".join(chunk.text.split("\nASSISTANT: ", 1)[1] for chunk in chunks) == text
    (whole,) = loader.session_to_chunks(session, granularity="session")
    assert whole.text.endswith(text)


def test_download_is_atomic_and_missing_cache_has_clear_error(tmp_path, monkeypatch):
    with pytest.raises(FileNotFoundError, match="longmemeval_oracle.json"):
        loader.ensure_longmemeval_cached(tmp_path, "oracle", False)

    class Download(io.BytesIO):
        headers = {"Content-Length": "3"}

    def incomplete(url, *, timeout):
        assert url.endswith("/longmemeval_oracle.json")
        return Download(b"[]")

    monkeypatch.setattr(loader, "urlopen", incomplete)
    with pytest.raises(OSError, match="Incomplete download"):
        loader.ensure_longmemeval_cached(tmp_path, "oracle")
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(loader, "urlopen", lambda *args, **kwargs: Download(b"[]\n"))
    assert loader.ensure_longmemeval_cached(tmp_path, "oracle").read_bytes() == b"[]\n"
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize("pattern", [";?~!", "현대자동차"])
def test_token_dense_turn_stays_inside_the_chunk_window(pattern):
    text = pattern * 200
    session = loader.LongMemEvalSession(
        "S-001", "2023/06/01 (Thu) 01:00", ({"role": "assistant", "content": text},)
    )
    chunks = loader.session_to_chunks(session)
    assert len(chunks) > 1
    assert "".join(chunk.text.split("\nASSISTANT: ", 1)[1] for chunk in chunks) == text


def test_real_official_oracle_samples_are_balanced_and_reproducible():
    path = loader.DEFAULT_CACHE / loader.DATASET_FILES["oracle"]
    if not path.exists():
        pytest.skip("Official LongMemEval oracle cache is missing.")
    sample = loader.load_longmemeval_tasks(split="oracle", allow_download=False)
    assert Counter(task.question_type for task in sample) == {
        "knowledge-update": 20,
        "multi-session": 20,
    }
    ids = [task.question_id for task in sample]
    assert len(set(ids)) == 40
    assert ids == [
        task.question_id
        for task in loader.load_longmemeval_tasks(split="oracle", allow_download=False)
    ]
    official = {row["question_id"]: row for row in json.loads(path.read_bytes())}
    for task in sample:
        row = official[task.question_id]
        assert task.answer == str(row["answer"])
        assert len(task.sessions) == len(row["haystack_sessions"])
        assert task.chunks and all(
            len(chunk.text) <= loader.DEFAULT_MAX_CHARS for chunk in task.chunks
        )
        assert set(task.answer_opaque_ids) <= {session.opaque_id for session in task.sessions}
        serialized = "".join(chunk.model_dump_json() for chunk in task.chunks)
        assert "has_answer" not in serialized
        assert not any(value in serialized for value in row["answer_session_ids"])


def test_no_annotations_in_backends_and_identical_structured_graph(tasks, tmp_path):
    task = tasks[0]
    expected = {chunk.source_ref: chunk.text for chunk in task.chunks}
    provider = run_longmemeval.DryRunProvider("test")
    state = TaskState(task_id=task.question_id, canvas_id=COMPOSITION_CANVAS, query=task.question)
    graphs = {}
    for name in ("long_context", "filesystem", "flat_graph", "memcanvas"):
        with memory_for_longmemeval(
            name,
            tmp_path,
            task.sessions,
            task.chunks,
            provider,
            ModelPricing(),
            run_longmemeval.DryRunEmbedder(),
            CostTracker(),
        ) as (backend, info, _):
            compiled = backend.compile_working_context(COMPOSER, state, 1600)
            _assert_clean(compiled.model_dump_json())
            if name == "long_context":
                assert compiled.included_refs == list(expected)
                assert all(body in compiled.text for body in expected.values())
            elif name == "filesystem":
                files = sorted(backend.root_dir.rglob("*.md"))
                assert len(files) == 1 + len(task.sessions)
                for path in files:
                    _assert_clean(path.as_posix())
                    _assert_clean(path.read_text(encoding="utf-8"))
                for chunk in task.chunks:
                    path = backend.root_dir / "sessions" / f"{chunk.doc_id}.md"
                    assert f"[{chunk.source_ref}]\n{chunk.text}" in path.read_text(encoding="utf-8")
            else:
                store = backend.workspace.store
                nodes = {}
                edges = set()
                for canvas in store.list_canvases():
                    _assert_clean(canvas.model_dump_json())
                    for node in store.list_working_nodes(canvas.id):
                        _assert_clean(node.model_dump_json())
                        if node.kind == "evidence":
                            nodes[node.source_ref] = node.content
                    for edge in store.list_working_edges(canvas.id):
                        _assert_clean(edge.model_dump_json())
                        src, dst = map(NodeRef.parse, (edge.src_ref, edge.dst_ref))
                        edges.add((src.node_id, dst.node_id, edge.relation, edge.rationale))
                assert nodes == expected
                assert edges and len(edges) == info["temporal_links"]
                graphs[name] = edges
                if name == "memcanvas":
                    assert [imp.capsule_id for imp in store.list_canvas_imports("epoch_2")] == [
                        "cap_epoch_1"
                    ]
                    assert len(store.list_canvas_imports(COMPOSITION_CANVAS)) == 2
                    for capsule in store.list_capsules():
                        _assert_clean(capsule.model_dump_json())
                        assert capsule.detail_index
                        snapshot = store.get_snapshot(
                            capsule.source_canvas_id, capsule.source_version
                        )
                        _assert_clean(snapshot.model_dump_json())
                    read = ReadOnlyMemory(backend).execute_tool(
                        COMPOSER, "inspect", {"node_ref": "epoch_2@v1:S-006_c1"}
                    )
                    assert read.ok
                    assert read.data["node"]["source_ref"] == "S-006#c1"
    assert graphs["memcanvas"] == graphs["flat_graph"]


def test_deterministic_scoring_numeric_update_and_session_recall(tasks):
    update, multi = tasks
    response = (
        '```json\n{"answer":"Previously 20 minutes. Currently 25.50 minutes.",'
        '"supporting_session_ids":["s-006","S-006","S-999"]}\n```'
    )
    score = score_answer_deterministic(update, response)
    assert score.deterministic_match and score.final_correct
    assert score.supporting_session_ids == ("S-006",)
    assert score.session_recall == 0.5
    for stale in (
        "20 minutes.",
        "Previously 25.5 minutes. Now 20.",
        "The old time used to be 25.5.",
    ):
        assert not score_answer_deterministic(update, stale).deterministic_match
    assert score_answer_deterministic(update, "25.5 minutes [S-003#c1, S-006]").session_recall == 1
    assert not score_answer_deterministic(multi, "Paris").deterministic_match
    assert score_answer_deterministic(multi, "Paris and Rome [S-003]").deterministic_match
    assert score_answer_deterministic(
        replace(update, answer="25:50 (or 25.5)"), "25:50"
    ).final_correct
    abstention = replace(update, question_id="example_abs")
    assert score_answer_deterministic(abstention, "").session_recall is None


@pytest.mark.parametrize(
    ("reply", "expected"), [("YES.", True), ("No", False), ("yesterday", None)]
)
def test_official_style_judge_is_metered_and_parses_explicit_verdicts(tasks, reply, expected):
    class MockJudge:
        model = "judge"

        def generate(self, messages, tools, *, temperature):
            assert not tools and temperature == 0.0
            system, evidence = messages
            assert (
                "updated answer" in system.content or "missing any required part" in system.content
            )
            assert json.loads(evidence.content) == {
                "question": task.question,
                "reference": task.answer,
                "candidate": "model answer",
            }
            return LLMResponse(content=reply, prompt_tokens=42, completion_tokens=2)

    for task in tasks:
        tracker = CostTracker(input_cost_per_1m=1, output_cost_per_1m=1)
        assert judge_longmemeval_answer(task, "model answer", MockJudge(), tracker) is expected
        assert tracker.summary.total_llm_tokens == 44
        assert tracker.summary.estimated_cost_usd == pytest.approx(0.000044)


def test_dryrun_all_backends_shared_prompt_and_resume(cache, monkeypatch):
    calls = []
    original = run_longmemeval.DryRunProvider

    class SpyProvider(original):
        def generate(
            self, messages: list[ChatMessage], tools: list[ToolSpec], *, temperature: float = 0.0
        ) -> LLMResponse:
            _assert_clean("".join(message.model_dump_json() for message in messages))
            if messages[0].content == LONGMEMEVAL_SYSTEM_PROMPT:
                calls.append(messages[0].content)
                assert "Held-out " in messages[-1].content
            else:
                assert all("Held-out " not in message.content for message in messages)
            return super().generate(messages, tools, temperature=temperature)

    def unexpected_network(*args, **kwargs):
        pytest.fail("dryrun must not access the network")

    monkeypatch.setattr(run_longmemeval, "DryRunProvider", SpyProvider)
    monkeypatch.setattr(run_longmemeval, "_load_gateway", unexpected_network)
    monkeypatch.setattr(run_longmemeval, "FastEmbedder", unexpected_network)
    monkeypatch.setattr(loader, "urlopen", unexpected_network)
    output = cache / "results"
    argv = [
        "--mode",
        "dryrun",
        "--cache-dir",
        str(cache),
        "--output-dir",
        str(output),
        "--limit",
        "2",
        "--models",
        "offline",
    ]
    assert run_longmemeval.main(argv) == 0
    assert calls == [LONGMEMEVAL_SYSTEM_PROMPT] * (2 * len(STANDARD_BACKENDS))
    data = json.loads((output / "results.json").read_bytes())
    assert not data["errors"]
    for task_rows in data["results"]["offline"].values():
        assert set(task_rows) == set(STANDARD_BACKENDS)
        assert all(row["score"]["judge_correct"] is None for row in task_rows.values())
        assert all(row["run"]["cost"]["llm_calls"] == 1 for row in task_rows.values())
        assert task_rows["amem"]["indexing"]["llm_calls"] > 0
        assert task_rows["raptor"]["indexing"]["llm_calls"] > 0
    summary = (output / "summary.md").read_text(encoding="utf-8")
    assert all(heading in summary for heading in ("Overall", "knowledge-update", "multi-session"))
    assert "Session recall" in summary and "`amem` | 2/2" in summary
    assert not json.loads((output / "spend.json").read_bytes())["requests"]
    assert len(list((output / "checkpoints").glob("*.json"))) == 14
    calls.clear()
    assert run_longmemeval.main(argv) == 0
    assert not calls
    assert json.loads((output / "results.json").read_bytes()) == data


def test_autonomous_indexing_is_task_blind_and_preserves_raw_evidence(tasks, tmp_path):
    task = tasks[0]

    class Author(run_longmemeval.DryRunProvider):
        def generate(self, messages, tools, *, temperature=0.0):
            contents = "\n".join(message.content for message in messages)
            _assert_clean(contents)
            assert task.question not in contents
            assert "supporting_session_ids" not in contents
            return super().generate(messages, tools, temperature=temperature)

    with memory_for_longmemeval(
        "memcanvas",
        tmp_path,
        task.sessions,
        task.chunks,
        Author("test"),
        ModelPricing(),
        run_longmemeval.DryRunEmbedder(),
        CostTracker(),
        memcanvas_index_mode="autonomous",
    ) as (backend, info, costs):
        assert costs and sum(cost.llm_calls for cost in costs) > 0
        assert info["index_mode"] == "autonomous"
        store = backend.workspace.store
        evidence = {
            node.source_ref: node.content
            for cap in store.list_capsules()
            for node in store.get_snapshot(cap.source_canvas_id, cap.source_version).nodes
            if node.id.startswith("S-")
        }
        assert evidence == {chunk.source_ref: chunk.text for chunk in task.chunks}


def test_mocked_live_budget_stop_resume_and_independent_judge(cache, monkeypatch):
    calls = []
    resolutions = []
    pricing = ModelPricing(input_per_1m=1, output_per_1m=1)

    class MockClient:
        def __init__(self, model):
            self.model = model

        def generate(self, messages, tools, *, temperature, max_output_tokens):
            _assert_clean("".join(message.model_dump_json() for message in messages))
            calls.append(self.model)
            if self.model == "fake/deepseek":
                assert messages[0].content == LONGMEMEVAL_SYSTEM_PROMPT
                content = '{"answer":"20","supporting_session_ids":["S-006"]}'
            else:
                assert json.loads(messages[1].content)["reference"] == "25.5"
                content = "Yes"
            return LLMResponse(content=content, prompt_tokens=100, completion_tokens=2)

    class MockGateway:
        def resolve(self, model, *, reasoning_effort, cache_dir):
            resolutions.append((model, reasoning_effort))
            profile = ModelProfile(alias=model, provider="mock", model_id=model, pricing=pricing)
            return MockClient(model), profile

    monkeypatch.setattr(run_longmemeval, "_load_gateway", lambda *args: MockGateway())
    output = cache / "live"
    ledger = cache / "shared" / "spend.db"
    argv = [
        "--mode",
        "live",
        "--cache-dir",
        str(cache),
        "--output-dir",
        str(output),
        "--budget-db",
        str(ledger),
        "--limit",
        "1",
        "--backends",
        "long_context",
        "--models",
        "fake/deepseek",
        "--judge-model",
        "fake/judge",
        "--no-download",
    ]
    assert run_longmemeval.main([*argv, "--budget-usd", "0.000001"]) == 1
    assert not calls
    assert "Probe envelope reached" in (output / "summary.md").read_text(encoding="utf-8")
    assert run_longmemeval.main([*argv, "--budget-usd", "0.1"]) == 0
    assert calls == ["fake/deepseek", "fake/judge"]
    assert resolutions[-2:] == [("fake/deepseek", "none"), ("fake/judge", "low")]
    records = json.loads((output / "results.json").read_bytes())
    result = records["results"]["fake/deepseek"]["test-knowledge-update"]["long_context"]
    assert not result["score"]["deterministic_match"]
    assert result["score"]["judge_correct"] and result["score"]["final_correct"]
    assert result["judging"]["prompt_tokens"] == 100
    spend = json.loads((output / "spend.json").read_bytes())
    assert spend["budget_db"] == str(ledger)
    assert sum(item["usd"] for item in spend["requests"]) == pytest.approx(0.000204)


def test_structured_epoch_keywords_are_extractive_deterministic_and_free(tmp_path):
    texts = ["quartz geodes geodes geodes"] * 4 + ["saffron cumin cumin cumin"] * 4
    sessions = tuple(
        loader.LongMemEvalSession(
            f"S-{i:03}", f"2023/06/{i:02}", ({"role": "user", "content": text},)
        )
        for i, text in enumerate(texts, 1)
    )

    class NoLLM:
        def generate(self, *args, **kwargs):
            pytest.fail("Structured indexing attempted to call a model")

    purposes = []
    for granularity in ("turn_window", "session"):
        chunks = tuple(
            chunk for session in sessions
            for chunk in loader.session_to_chunks(session, granularity=granularity)
        )
        with memory_for_longmemeval(
            "memcanvas", tmp_path, sessions, chunks, NoLLM(), ModelPricing(),
            run_longmemeval.DryRunEmbedder(), CostTracker(),
        ) as (backend, _, costs):
            assert costs == []
            purposes.append({
                cap.id: cap.contract.purpose for cap in backend.workspace.store.list_capsules()
            })
    assert purposes[0] == purposes[1]
    assert purposes[0]["cap_epoch_1"].endswith("Keywords: geodes, quartz.")
    assert purposes[0]["cap_epoch_2"].endswith("Keywords: cumin, saffron.")
