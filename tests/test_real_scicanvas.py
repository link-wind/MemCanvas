"""Offline PDF identity, FTS, factual grading, and shared backend integration."""

from __future__ import annotations

import io
import json
import urllib.request
from dataclasses import replace

import pytest
from memcanvas_eval.runtime import ChatMessage, CostTracker, LLMResponse, ModelPricing, TaskState
from memcanvas.workspace import MemCanvasWorkspace
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from benchmarks.real_scicanvas.evaluator import (
    BACKENDS,
    SYSTEM_PROMPT,
    build_graphs,
    make_topics,
    memory_for_real_scicanvas,
)
from benchmarks.real_scicanvas.loader import (
    Paper,
    ingest_corpus,
    load_corpus,
    load_manifest,
    verify_pdf,
)
from benchmarks.real_scicanvas.tasks import TASKS, Criterion, TaskSpec
from benchmarks.real_scicanvas.verifier import bind_tasks, task_coverage, verify_answer
from experiments.autonomous_authoring import COMPOSER, COMPOSITION_CANVAS, runtime
from experiments.run_autonomous import ReadOnlyMemory

# These impossible arXiv months exist only in synthetic offline fixtures.
PAPERS = (
    Paper("0000.00001", "agent_memory", "Fixture One", ("Fixture Author",)),
    Paper("0000.00002", "rag", "Fixture Two", ("Fixture Writer",)),
)
SPEC = TaskSpec(
    "comparison", "comparison", "Name both tools (left and right).",
    (
        Criterion("left", PAPERS[0].arxiv_id, "Recursive marker", ("recursive",)),
        Criterion("right", PAPERS[1].arxiv_id, "Retrieval marker", ("retrieval",)),
    ),
)


def _pdf(paper, abstract):
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    rows = (paper.title, *paper.authors, "Abstract", abstract, f"arXiv:{paper.arxiv_id}v1")
    content = "BT /F1 12 Tf 40 750 Td " + " 0 -18 Td ".join(f"({line}) Tj" for line in rows) + " ET"
    stream = DecodedStreamObject()
    stream.set_data(content.encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    result = io.BytesIO()
    writer.write(result)
    return result.getvalue()


@pytest.fixture
def corpus_fixture(tmp_path):
    seed = tmp_path / "downloaded"
    seed.mkdir()
    for paper, abstract in zip(PAPERS, ("Recursive marker.", "Retrieval marker."), strict=True):
        (seed / (paper.doc_id + ".pdf")).write_bytes(_pdf(paper, abstract))
    with MemCanvasWorkspace(tmp_path / "memcanvas.db") as workspace:
        assert ingest_corpus(
            workspace.store, tmp_path, PAPERS, local_pdfs=(seed,), download=False
        ) == {}
        corpus = load_corpus(workspace.store, tmp_path, PAPERS, strict=False)
        yield workspace.store, corpus


def test_strict_download_checks_page_one_and_rejects_fallbacks(tmp_path, monkeypatch):
    paper = PAPERS[0]

    payload = _pdf(paper, "Recursive marker.")
    title, authors, receipt = verify_pdf(paper, payload)
    assert title == paper.title and authors == list(paper.authors)
    assert receipt["arxiv_version"] == "0000.00001v1"
    assert len(receipt["pdf_sha256"]) == 64
    with pytest.raises(ValueError, match="does not identify"):
        verify_pdf(replace(paper, arxiv_id=PAPERS[1].arxiv_id), payload)
    with pytest.raises(ValueError, match="does not contain"):
        verify_pdf(replace(paper, title=PAPERS[1].title), payload)
    with pytest.raises(ValueError, match="does not contain"):
        verify_pdf(paper, _pdf(replace(paper, authors=()), "Fixture Author is cited."))
    requests = []

    def fetch(request, *, timeout):
        requests.append(request.full_url)
        return io.BytesIO(payload if len(requests) == 1 else b"<html>Abstract</html>")

    monkeypatch.setattr(urllib.request, "urlopen", fetch)
    with MemCanvasWorkspace(tmp_path / "memcanvas.db") as workspace:
        failures = ingest_corpus(workspace.store, tmp_path, PAPERS)
        assert list(failures) == [PAPERS[1].arxiv_id]
        assert "does not contain a PDF" in failures[PAPERS[1].arxiv_id]
        assert [doc.id for doc in workspace.store.list_documents()] == [paper.doc_id]
    assert requests == [f"https://arxiv.org/pdf/{item.arxiv_id}.pdf" for item in PAPERS]
    assert not (tmp_path / "corpus" / (PAPERS[1].doc_id + ".pdf")).exists()


def test_loader_reuses_fts_chunks_and_fails_closed_on_pdf_changes(corpus_fixture, tmp_path):
    store, corpus = corpus_fixture
    assert len(corpus.papers) == 2
    assert corpus.coverage["agent_memory"] == corpus.coverage["rag"] == 1
    ((document, chunk, _),) = store.search_doc_chunks("Recursive marker", limit=1)
    assert document.id == PAPERS[0].doc_id
    assert chunk.source_ref in corpus.chunks
    assert store.resolve_source_ref(chunk.source_ref)[1] == chunk
    with pytest.raises(ValueError, match="40–50 verified PDFs"):
        load_corpus(store, tmp_path, PAPERS)
    pdf = tmp_path / corpus.documents[document.id].file_path
    pdf.write_bytes(_pdf(PAPERS[0], "Changed but valid."))
    assert len(load_corpus(store, tmp_path, PAPERS, strict=False).papers) == 1


def _answer(task):
    return {"answers": [
        {
            "criterion": c.key, "value": c.accepted[0],
            "citation": task.evidence_refs[c.key][0], "quote": c.anchor,
        }
        for c in task.spec.criteria
    ]}


def test_rubric_enforces_values_exact_quotes_and_multi_paper_coverage(corpus_fixture):
    _, corpus = corpus_fixture
    (task,), errors = bind_tasks(corpus, (SPEC,))
    assert not errors and task_coverage((task,))["evidence_criteria"] == 2
    answer = _answer(task)
    score = verify_answer(task, corpus, json.dumps(answer))
    assert score.passed and score.hallucination_rate == 0 and score.paper_coverage == 1
    answer["answers"].pop()
    score = verify_answer(task, corpus, json.dumps(answer))
    assert not score.passed and score.hallucination_rate == 0 and score.paper_coverage == 0.5
    empty = verify_answer(task, corpus, '{"answers":[]}')
    assert not empty.passed and empty.hallucination_rate is None

    stale = replace(SPEC.criteria[1], anchor="Invented evidence")
    bound, errors = bind_tasks(corpus, (replace(SPEC, criteria=(SPEC.criteria[0], stale)),))
    assert not bound and "evidence span absent" in errors[SPEC.task_id][0]
    with pytest.raises(ValueError, match="Invalid cross-paper rubric"):
        bind_tasks(corpus, (replace(SPEC, criteria=(SPEC.criteria[0],)),))


@pytest.mark.parametrize(
    "corruption", ("wrong_paper", "wrong_value", "fake_citation", "fake_quote")
)
def test_rubric_counts_unsupported_claims(corpus_fixture, corruption):
    _, corpus = corpus_fixture
    (task,), _ = bind_tasks(corpus, (SPEC,))
    answer = _answer(task)
    left, right = answer["answers"]
    if corruption == "wrong_paper":
        left.update(citation=right["citation"], quote=right["quote"])
    elif corruption == "wrong_value":
        left["value"] = right["value"]
    elif corruption == "fake_citation":
        left["citation"] = f"{PAPERS[0].doc_id}#p99_c99"
    else:
        left["quote"] += " made up"
    score = verify_answer(task, corpus, json.dumps(answer))
    assert score.unsupported_claims == 1 and score.hallucination_rate == 0.5
    assert not score.passed and score.paper_coverage == 0.5


def test_rubric_accepts_fenced_json_concise_values_and_pdf_line_hyphens(tmp_path):
    seed = tmp_path / "downloaded"
    seed.mkdir()
    (seed / (PAPERS[0].doc_id + ".pdf")).write_bytes(
        _pdf(PAPERS[0], "Recursive marker for task decomposi-\ntion.")
    )
    (seed / (PAPERS[1].doc_id + ".pdf")).write_bytes(
        _pdf(PAPERS[1], "Retrieval marker across indexed chunks.")
    )
    with MemCanvasWorkspace(tmp_path / "memcanvas.db") as workspace:
        assert ingest_corpus(
            workspace.store, tmp_path, PAPERS, local_pdfs=(seed,), download=False
        ) == {}
        corpus = load_corpus(workspace.store, tmp_path, PAPERS, strict=False)
    (task,), errors = bind_tasks(corpus, (SPEC,))
    assert not errors
    payload = _answer(task)
    payload["answers"][0]["value"] = "Recursive clustering of indexed passages"
    payload["answers"][0]["quote"] = "Recursive marker for task decomposition."
    fenced = "Summary:\n```json\n" + json.dumps(payload) + "\n```"
    score = verify_answer(task, corpus, fenced)
    assert score.passed and score.hallucination_rate == 0 and score.paper_coverage == 1
    assert verify_answer(task, corpus, fenced + "\n" + fenced).valid_schema is False


def test_catalog_and_all_backends_share_a_task_blind_corpus(corpus_fixture, tmp_path):
    pytest.importorskip("umap", reason="RAPTOR clustering requires the research group")
    manifest = load_manifest()
    assert 40 <= len(manifest) <= 50 and 15 <= len(TASKS) <= 20
    assert {c.arxiv_id for t in TASKS for c in t.criteria} <= {p.arxiv_id for p in manifest}

    class Embedder:
        def embed(self, texts, *, query=False):
            return [(1.0, 0.0) if "Recursive" in text else (0.0, 1.0) for text in texts]

    class Model:
        model = "offline-test"

        def __init__(self, answer):
            self.answer = answer
            self.prompts: list[tuple[str, str]] = []

        def generate(self, messages: list[ChatMessage], tools, *, temperature=0):
            if messages[0].content == SYSTEM_PROMPT:
                self.prompts.append((messages[0].content, messages[2].content))
                return LLMResponse(content=self.answer)
            return LLMResponse(content="Summary of corpus passages.")

    _, corpus = corpus_fixture
    (task,), _ = bind_tasks(corpus, (SPEC,))
    model = Model(json.dumps(_answer(task)))
    topics = make_topics(corpus)
    graphs = build_graphs(topics)
    assert {node.source_ref for g in graphs.values() for node in g.snapshot.nodes} == set(
        corpus.chunks
    )
    for name in BACKENDS:
        with memory_for_real_scicanvas(
            name, tmp_path / name, corpus, topics, graphs, model, Embedder(), CostTracker(),
            max_context_tokens=2000,
        ) as backend:
            result = runtime(ReadOnlyMemory(backend), model, ModelPricing(),
                             system_prompt=SYSTEM_PROMPT).run_task(
                agent_id=COMPOSER,
                task_state=TaskState(
                    task_id=task.spec.task_id, canvas_id=COMPOSITION_CANVAS,
                    query=task.spec.question,
                ),
                working_budget=400,
                task_prompt=task.prompt,
            )
            assert verify_answer(task, corpus, result.final_answer).passed
    assert model.prompts == [(SYSTEM_PROMPT, task.prompt)] * len(BACKENDS)
