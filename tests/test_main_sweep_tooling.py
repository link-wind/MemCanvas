"""Offline tests for Stage 3.5 caching, planning, resumption and reporting."""

# ruff: noqa: E402

from __future__ import annotations

import importlib
import json
import sqlite3
import sys
import urllib.request
from argparse import ArgumentParser
from array import array
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
from memcanvas.compiler import try_load_local_embedder
from memcanvas_eval.runtime import ModelPricing
from memcanvas_eval.backends.retrieval import BGE_MODEL, FastEmbedder

fastembed = pytest.importorskip("fastembed", reason="Paper sweep tests require the research group")
np = pytest.importorskip("numpy", reason="Paper sweep tests require the research group")
pytest.importorskip("sklearn", reason="The paper sweep includes LongMemEval")

from experiments import analyze_paper_main_sweep as analyze
from experiments import run_paper_main_sweep as sweep
from experiments import run_real_scicanvas as real
from experiments.probe_budget import MAX_PROBE_USD, MAX_SWEEP_USD, ProbeBudget, ProbeLimitReached
from experiments.run_autonomous import reasoning_effort, write_json
from experiments.run_longmemeval import _checkpoint_path


def _json(path):
    return json.loads(path.read_bytes())


def _forbid_call(*args, **kwargs):
    pytest.fail("Unexpected offline network or subprocess call")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _forbid_call)


def test_vector_cache_persists_deduplicated_float32_vectors(tmp_path, monkeypatch):
    calls = []
    configs = []
    vectors = {"alpha": (0.125, 0.25), "beta": (0.375, 0.625), "gamma": (-0.5, 0.0)}

    class FakeEmbedding:
        def __init__(self, **kwargs):
            configs.append(kwargs)

        def embed(self, texts):
            calls.append(("document", list(texts)))
            return (np.array(vectors[text], dtype=np.float32) for text in texts)

        def query_embed(self, texts):
            calls.append(("query", list(texts)))
            return (np.array(vectors[text][::-1], dtype=np.float32) for text in texts)

    monkeypatch.setattr(fastembed, "TextEmbedding", FakeEmbedding)
    texts = ["beta", "alpha", "beta"]
    first = try_load_local_embedder(cache_dir=tmp_path, local_files_only=True)
    assert isinstance(first, FastEmbedder)
    assert first.embed([]) == []
    assert first.embed(texts) == [vectors[text] for text in texts]
    assert calls == [("document", ["beta", "alpha"])]
    assert configs[-1]["threads"] == 4 and configs[-1]["local_files_only"]

    db_path = tmp_path / "vectors.sqlite"
    second = FastEmbedder(vector_cache_db=db_path, threads=None)
    assert configs[-1]["threads"] is None
    assert second.embed(texts[::-1]) == [vectors[text] for text in texts[::-1]]
    assert second.embed(texts, query=True) == [vectors[text][::-1] for text in texts]
    assert second.embed(texts, query=True) == [vectors[text][::-1] for text in texts]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = pool.map(second.embed, [["alpha", "gamma"]] * 4)
        assert list(results) == [[vectors["alpha"], vectors["gamma"]]] * 4
    assert calls == [
        ("document", ["beta", "alpha"]), ("query", ["beta", "alpha"]), ("document", ["gamma"]),
    ]

    with sqlite3.connect(db_path) as db:
        rows = db.execute("SELECT model, is_query, text_sha256, vec FROM embeddings").fetchall()
    assert len(rows) == 5
    assert (BGE_MODEL, 0, sha256(b"alpha").hexdigest(), array("f", vectors["alpha"]).tobytes()
            ) in rows


def test_budget_preserves_pilot_cap_and_meters_shared_sweep(tmp_path):
    path = tmp_path / "api_budget.db"
    assert MAX_PROBE_USD == 1.50
    assert MAX_SWEEP_USD == 15.0
    with pytest.raises(ValueError, match="1.5"):
        ProbeBudget(path, 1.51)
    for invalid in (0.0, 15.01, float("nan")):
        with pytest.raises(ValueError):
            ProbeBudget(path, invalid, max_limit_usd=MAX_SWEEP_USD)
    budget = ProbeBudget(path, 9.50, max_limit_usd=MAX_SWEEP_USD)
    request = budget.reserve("model", 8.75)
    budget.settle(request, 8.0, "metered")
    restarted = ProbeBudget(path, 9.50, max_limit_usd=MAX_SWEEP_USD)
    with pytest.raises(ProbeLimitReached):
        restarted.reserve("other-model", 1.51)
    assert restarted.totals() == [dict(model="model", status="metered", calls=1, usd=8.0)]


def _values(command, flag):
    index = command.index(flag) + 1
    values = []
    for value in command[index:]:
        if value.startswith("--"):
            break
        values.append(value)
    return values


def test_entire_plan_is_offline_and_accepted_by_all_runner_parsers(
    tmp_path, monkeypatch, capsys,
):
    monkeypatch.setattr(sweep, "_preflight", _forbid_call)
    monkeypatch.setattr(sweep.subprocess, "run", _forbid_call)
    assert sweep.main(["--mode", "plan", "--output-dir", str(tmp_path)]) == 0
    plan = _json(tmp_path / "sweep_plan.json")
    printed = capsys.readouterr().out
    assert set(run["suite"] for run in plan["runs"]) == set(sweep.SUITES)
    assert plan["budget_usd"] == 9.5
    assert not (tmp_path / "api_budget.db").exists()
    assert Counter(run["suite"] for run in plan["runs"]) == {
        "autonomous": 2, "scicanvas_hard": 2, "rq3": 1, "longmemeval": 2, "real_scicanvas": 1,
    }
    runs = {run["name"]: run["command"] for run in plan["runs"]}
    expected = {
        "s1a_four_hop": {"--task": ["four-hop"], "--models": list(sweep.ALL_MODELS)},
        "s1b_high_compression": {
            "--task": ["high-compression"], "--models": list(sweep.ALL_MODELS),
        },
        "s2a_primary": {
            "--task-limit": ["12"], "--papers-per-task": ["72"], "--working-budget": ["800"],
            "--amem-max-notes": ["100"], "--preset": ["full"],
            "--models": list(sweep.PRIMARY_MODELS),
        },
        "s2b_flagship": {
            "--task-limit": ["12"], "--papers-per-task": ["72"], "--working-budget": ["800"],
            "--models": [sweep.FLAGSHIP_MODEL], "--backends": list(sweep.FLAGSHIP_BACKENDS),
        },
        "s3_rq3_topologies": {"--models": list(sweep.ALL_MODELS)},
        "s4a_longmemeval": {
            "--split": ["s"], "--question-types": ["knowledge-update", "multi-session"],
            "--limit": ["40"], "--seed": ["42"], "--granularity": ["turn_window"],
            "--memcanvas-index-mode": ["structured"], "--backends": list(sweep.COMMON_BACKENDS),
            "--models": list(sweep.PRIMARY_MODELS),
        },
        "s4b_longmemeval_raptor": {
            "--limit": ["10"], "--backends": ["raptor"], "--models": [sweep.PRIMARY_MODELS[0]],
        },
        "s5_real_scicanvas": {
            "--workspace": ["workspaces/real_scicanvas"], "--limit": ["18"],
            "--index-mode": ["structured"], "--max-context-tokens": ["1000000"],
            "--models": list(sweep.ALL_MODELS), "--backends": list(sweep.COMMON_BACKENDS),
        },
    }
    assert set(runs) == set(expected)

    class Parsed(Exception):
        pass

    parse_args = ArgumentParser.parse_args

    def capture(parser, args=None, namespace=None):
        raise Parsed(parse_args(parser, args, namespace))

    monkeypatch.setattr(ArgumentParser, "parse_args", capture)
    for name, command in runs.items():
        assert name in printed
        assert command[:2] == [sys.executable, "-m"]
        assert _values(command, "--output-dir") == [str(tmp_path / name)]
        assert _values(command, "--budget-db") == [str(tmp_path / "api_budget.db")]
        assert _values(command, "--budget-usd") == ["9.5"]
        assert "--allow-sweep-budget" in command
        if name != "s3_rq3_topologies":
            assert "--local-embeddings" in command
            assert _values(command, "--embedding-cache") == [".cache/fastembed"]
        for flag, values in expected[name].items():
            assert _values(command, flag) == values
        if name.startswith("s1"):
            assert len(_values(command, "--backends")) == 8
        monkeypatch.setattr(sys, "argv", command[2:])
        with pytest.raises(Parsed) as parsed:
            importlib.import_module(command[2]).main()
        assert parsed.value.args[0].allow_sweep_budget
    assert reasoning_effort("custom/DEEPSEEK-anything") == "none"
    assert reasoning_effort("codex/gpt-6-luna") == "low"


def test_live_resume_and_missing_model_preflight(tmp_path, monkeypatch):
    advertised = {}
    checks = []
    launched = []

    def discover(provider):
        checks.append(provider)
        return advertised

    gateway = SimpleNamespace(discover_models=discover)
    monkeypatch.setattr(sweep, "_load_gateway", lambda *args: gateway)

    def execute(command, **kwargs):
        name = _values(command, "--output-dir")[0].rsplit("/", 1)[-1]
        launched.append(name)
        ledger = ProbeBudget(tmp_path / "api_budget.db", 9.50, max_limit_usd=MAX_SWEEP_USD)
        request = ledger.reserve(sweep.ALL_MODELS[0], 0.1)
        ledger.settle(request, 0.05, "metered")
        return SimpleNamespace(returncode=int(len(launched) == 2))

    monkeypatch.setattr(sweep.subprocess, "run", execute)
    cli = ["--mode", "live", "--output-dir", str(tmp_path), "--suites", "autonomous"]
    assert sweep.main(cli) == 1
    assert launched == []
    assert "did not advertise" in _json(tmp_path / "sweep_status.json")["error"]
    advertised.update(dict.fromkeys(sweep.ALL_MODELS))
    assert sweep.main(cli) == 1
    assert _json(tmp_path / "sweep_status.json")["suites"]["autonomous"] == "failed"
    assert sweep.main([*cli, "--budget-usd", "10"]) == 0
    assert launched == ["s1a_four_hop", "s1b_high_compression", "s1b_high_compression"]
    state = _json(tmp_path / "sweep_status.json")
    assert state["suites"]["autonomous"] == "complete"
    assert [entry["attempts"] for entry in state["runs"].values()] == [1, 2]
    assert checks == ["magpie"] * 3
    spend = _json(tmp_path / "spend.json")
    assert spend["limit_usd"] == 10
    assert spend["committed_usd"] == pytest.approx(0.15)


def _run_data(tokens=350, usd=0.002):
    return {
        "steps_taken": 3,
        "cost": {
            "prompt_tokens": tokens - 50, "completion_tokens": 50, "estimated_cost_usd": usd,
        },
    }


def _real_row(model, task, backend="memcanvas"):
    return {
        "model": model, "task_id": task, "backend": backend, "status": "complete",
        "run": _run_data(),
        "score": {
            "passed": True, "expected_criteria": 3, "supported_criteria": 3,
            "paper_coverage": 1.0, "hallucination_rate": 0.0,
        },
    }


def test_real_cli_custom_models_and_summary(tmp_path, monkeypatch):
    models = ("codex/gpt-6-luna", "workbuddy/deepseek-v4-pro")
    seen = []

    @dataclass
    class Spec:
        task_id: str

    @dataclass
    class Task:
        spec: Spec

    tasks = tuple(Task(Spec(f"real-{i}")) for i in range(18))
    monkeypatch.setattr(real, "load_corpus", lambda *a: SimpleNamespace(documents={}))
    monkeypatch.setattr(real, "load_manifest", lambda: ())
    monkeypatch.setattr(real, "bind_tasks", lambda corpus: (tasks, {}))
    monkeypatch.setattr(real, "FastEmbedder", lambda **kw: object())

    def resolve(model, **kwargs):
        seen.append((model, kwargs["reasoning_effort"]))
        return SimpleNamespace(model=model), SimpleNamespace(
            model_id=model, supports_tools=True,
            pricing=ModelPricing(input_per_1m=1, output_per_1m=2),
        )

    monkeypatch.setattr(real, "magpie_gateway", lambda: SimpleNamespace(
        discover_models=lambda provider: dict.fromkeys(models), resolve=resolve,
    ))

    def capture(args, corpus, selected, model, provider, embedder, errors, results):
        for task in selected:
            results.append(_real_row(model, task.spec.task_id))
            results.append(dict(model=model, task_id=task.spec.task_id,
                                backend="long_context", status="context_limit"))

    monkeypatch.setattr(real, "_capture_arm", capture)
    output = tmp_path / "out"
    command = [
        "real", "run", "--workspace", str(tmp_path), "--output-dir", str(output),
        "--models", *models, "--backends", "memcanvas", "long_context",
        "--limit", "2", "--budget-usd", "9.50",
    ]
    monkeypatch.setattr(sys, "argv", command)
    with pytest.raises(SystemExit, match="2"):
        real.main()
    monkeypatch.setattr(sys, "argv", [*command, "--allow-sweep-budget"])
    assert real.main() == 0
    assert seen == [(models[0], "low"), (models[1], "none")]
    assert len(_json(output / "results.json")["results"]) == 8
    assert _json(output / "spend.json")["limit_usd"] == 9.50
    summary = (output / "summary.md").read_text()
    for expected in (
        "| Task Pass | 2/2 (100.0%) |", "| Criteria Supported | 6/6 (100.0%) |",
        "| Paper Coverage | 100.0% |", "| Hallucination Rate | 0.0% |",
        "| Avg Steps | 3.0 |", "| Query Tokens | 700 |", "| Query USD | $0.00400 |",
        "| context_limit | 0 | 2 |",
    ):
        assert expected in summary


def _composition(success, task_id="t0"):
    run = _run_data()
    return {
        "run": dict(run, task_id=task_id),
        "score": {
            "task_id": task_id, "task_success": success, "total_llm_tokens": 350,
            "estimated_cost_usd": 0.002, "constraint_satisfaction": 0.75,
            "citation_f1": 0.5, "negative_transfer_rate": 0.25,
        },
        "indexing": _run_data(100)["cost"],
        "authoring_tokens": 700, "authoring_usd": 0.005,
    }


def _longmem(correct, tokens):
    return {
        "question_type": "multi-session", "run": _run_data(tokens),
        "score": {
            "final_correct": correct, "judge_correct": correct, "session_recall": 0.5,
            "token_f1": 0.0,
        },
        "indexing": _run_data(110)["cost"], "judging": _run_data(120)["cost"],
    }


def _fixture_outputs(root):
    model = sweep.PRIMARY_MODELS[0]
    other = sweep.PRIMARY_MODELS[1]
    slug = model.split("/")[-1]
    auto = root / "s1a_four_hop" / slug
    audit = [{"topic_id": "topic-a", "ground_count": 9, "extracted_count": 8,
              "authored_risk_count": 8, "omission_count": 4, "rescued_count": 3}]
    write_json(auto / "results.json", {
        "audit": audit, "results": {"memcanvas": _composition(True),
                                    "without_linter": _composition(False)}, "errors": {},
    })
    compression = root / "s1b_high_compression" / slug
    write_json(compression / "compose_memcanvas.json", _composition(False))
    write_json(compression / "audit.json", audit)

    hard = root / "s2a_primary"
    hard_rows = []
    for i in range(8):
        for backend, success in (("memcanvas", i < 7), ("without_linter", i in {6, 7})):
            hard_rows.append(dict(
                model=model, task_id=f"t{i}", backend=backend, result=_composition(success, f"t{i}")
            ))
    # This arm has the same task ID as a MemCanvas item from a different model.
    hard_rows.append(dict(model=other, task_id="t0", backend="without_linter",
                          result=_composition(False)))
    write_json(hard / "results.json", {"mode": "live", "rows": hard_rows, "errors": {}})
    flagship = root / "s2b_flagship"
    key = sha256(sweep.FLAGSHIP_MODEL.encode()).hexdigest()[:16]
    write_json(
        flagship / "checkpoints" / "hard-v1-live-42-72" / key /
        "t0" / "extractive-800-5" / "memcanvas" / "result.json", _composition(True),
    )

    rq3 = root / "s3_rq3_topologies"
    methods = ("memcanvas_scoped", "flat_broadcast")
    rq3_rows = [
        dict(
            model=model, topology="diamond", method=method, consistency_pass=method == methods[0],
            exact_wave_scope_match=method == methods[0], total_tokens=100 + 50 * i,
            estimated_cost_usd=0.001, redundant_worker_invocations=i * 2,
        ) for i, method in enumerate(methods)
    ]
    write_json(rq3 / "results.json", {
        "rows": rq3_rows[:1], "aggregate": {}, "error": "interrupted",
    })
    write_json(rq3 / "checkpoints" / "rq3-v1-live-500" / "model" / "diamond"
               / "flat_broadcast.json", rq3_rows[1])

    longmem = root / "s4a_longmemeval"
    write_json(longmem / "manifest.json", {
        "models": [model], "tasks": {"q1": "digest"}, "backends": ["memcanvas", "dense_rag"],
    })
    write_json(longmem / "results.json", {"results": {model: {"q1": {
        "memcanvas": _longmem(True, 900),
    }}}})
    write_json(_checkpoint_path(longmem, model, "q1", "memcanvas"), _longmem(True, 900))
    write_json(_checkpoint_path(longmem, model, "q1", "dense_rag"), _longmem(True, 1100))
    write_json(root / "s4b_longmemeval_raptor" / "results.json", {
        "results": {model: {"q1": {"raptor": _longmem(False, 1300)}}},
    })

    real_out = root / "s5_real_scicanvas"
    context_limit = dict(model=model, task_id="real-1", backend="long_context",
                         status="context_limit")
    write_json(real_out / "results.json", {"results": [context_limit], "errors": {}})
    write_json(real_out / slug / "memcanvas" / "real-1.json", _real_row(model, "real-1"))


def test_analyzer_outputs_paired_statistics_tables_and_vector_figures(tmp_path):
    _fixture_outputs(tmp_path)
    assert analyze.main(["--sweep-dir", str(tmp_path)]) == 0
    artifact = tmp_path / "paper_metrics.json"
    metrics = _json(artifact)
    assert set(metrics["suites"]) == set(sweep.SUITES)
    assert metrics["bootstrap"] == {"resamples": 2000, "seed": 42, "level": 0.95}
    assert len(metrics["overall"]["per_model"]) == 3
    hard = metrics["suites"]["scicanvas_hard"]
    pair = hard["comparisons"]["pooled"]["without_linter"]
    assert (pair["n_pairs"], pair["wins"], pair["losses"], pair["ties"]) == (8, 6, 1, 1)
    assert pair["p_value"] == 0.125
    assert pair["delta_ci"]["mean"] == 0.625
    assert pair["delta_ci"]["ci_low"] == 0.125
    assert pair["delta_ci"]["ci_high"] == 1.0
    assert hard["pooled"]["memcanvas"]["n_complete"] == 9
    rq3 = metrics["suites"]["rq3"]
    assert rq3["comparisons"]["pooled"]["flat_broadcast"]["n_pairs"] == 1
    longmem = metrics["suites"]["longmemeval"]
    assert longmem["pooled"]["memcanvas"]["metrics"]["query_tokens"]["mean"] == 900
    assert longmem["comparisons"]["pooled"]["raptor"]["n_pairs"] == 1
    real_data = metrics["suites"]["real_scicanvas"]["pooled"]
    assert real_data["long_context"]["success_ci"] is None
    assert real_data["long_context"]["n_context_limit"] == 1
    assert real_data["memcanvas"]["metrics"]["criteria_supported"]["mean"] == 1.0
    assert metrics["silent_omissions"]["pooled"]["rescue_rate"] == 0.75
    assert metrics["coverage"]["s1b_high_compression"]["completed"] == 1
    assert metrics["coverage"]["s2b_flagship"]["completed"] == 1
    tex = (tmp_path / "paper_tables.tex").read_text()
    assert tex.count(r"\toprule") == tex.count(r"\bottomrule") == len(sweep.SUITES) + 4
    assert r"\label{tab:main-paired-scicanvas-hard}" in tex
    assert r"without\_linter" in tex
    markdown = (tmp_path / "paper_report.md").read_text()
    assert "Exact McNemar p" in markdown and "0.125" in markdown

    figures = {
        "fig_silent_omission_rescue", "fig_scicanvas_hard_ablations", "fig_rq3_topologies",
        "fig_longmemeval_efficiency",
    }
    files = list((tmp_path / "figures").iterdir())
    assert {p.stem for p in files} == figures
    for file in files:
        if file.suffix == ".svg":
            root = ElementTree.parse(file).getroot()
            assert root.tag == "{http://www.w3.org/2000/svg}svg"
            assert root.findall(".//{*}circle")
        else:
            assert file.suffix == ".pdf" and file.read_bytes().startswith(b"%PDF-")
    assert analyze.main([str(tmp_path)]) == 0
    assert _json(artifact) == metrics


def test_analyzer_handles_empty_sweep(tmp_path):
    assert analyze.main([str(tmp_path)]) == 0
    metrics = _json(tmp_path / "paper_metrics.json")
    assert metrics["overall"]["pooled"] == {}
    assert all(run["completed"] == 0 for run in metrics["coverage"].values())
    assert len(list((tmp_path / "figures").iterdir())) == 4
