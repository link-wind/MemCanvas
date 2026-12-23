"""Ensure memcanvas-core and memcanvas-mcp remain pure, lightweight, and decoupled from harnesses."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = {
    "fastembed",
    "numpy",
    "sklearn",
    "scikit_learn",
    "umap",
    "memcanvas_eval",
    "research",
    "benchmarks",
    "experiments",
}
HARNESS = {
    "fastapi",
    "uvicorn",
    "starlette",
    "memcanvas_server",
    "memharness_harness",
    "memharness_memory",
    "memharness_server",
    "memharness_guards",
}
FORBIDDEN = {
    "memcanvas-core": RESEARCH | HARNESS | {"memcanvas_mcp"},
    "memcanvas-mcp": RESEARCH | HARNESS,
}


def _imports(tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            yield node.lineno, node.module


def check(root: Path = ROOT) -> int:
    errors = 0
    scanned = 0
    for package, forbidden in FORBIDDEN.items():
        for path in sorted((root / "packages" / package / "src").rglob("*.py")):
            scanned += 1
            tree = ast.parse(path.read_bytes(), filename=str(path))
            for line, module in _imports(tree):
                if module.partition(".")[0] in forbidden:
                    print(
                        f"{path.relative_to(root)}:{line}: {package} must not import {module}",
                        file=sys.stderr,
                    )
                    errors += 1
    print(f"memcanvas boundaries: {scanned} files, {errors} errors")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(check())
