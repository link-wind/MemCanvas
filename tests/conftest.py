"""Keep optional benchmark imports out of product-only pytest collection."""

from importlib.util import find_spec
from pathlib import Path

import pytest

RESEARCH_SUITES = {
    "test_autonomous_probe.py",
    "test_backends_and_bench.py",
    "test_hard_and_rq3_topologies.py",
    "test_longmemeval.py",
    "test_main_sweep_tooling.py",
    "test_paper_stats_suite.py",
    "test_real_scicanvas.py",
    "test_research_backends.py",
}


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    # Marker filtering happens after module imports. Avoid importing optional dependencies first.
    product_only = config.getoption("markexpr").strip() == "not research"
    if collection_path.name in RESEARCH_SUITES and (
        product_only or find_spec("memcanvas_eval") is None
    ):
        return True
    return None


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if item.path.name in RESEARCH_SUITES:
            item.add_marker(pytest.mark.research)


@pytest.fixture(autouse=True)
def isolated_model_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("MEMCANVAS_MODEL_CACHE_PATH", str(tmp_path / "cache" / "models.db"))
