"""Prevent reverse imports from product packages, including function-local imports."""

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = {
    "fastembed",
    "numpy",
    "sklearn",
    "scikit-learn",
    "scikit_learn",
    "umap",
    "memcanvas_eval",
    "research",
    "benchmarks",
    "experiments",
}
FORBIDDEN = {
    "memcanvas-core": RESEARCH | {"memcanvas_server", "memcanvas_mcp"},
    "memcanvas-mcp": RESEARCH | {"memcanvas_server"},
    "memcanvas-server": RESEARCH,
}


def imports(tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.lineno, node.module
        elif isinstance(node, ast.Call) and node.args:
            # Also check literal dynamic imports, e.g. importlib.import_module("numpy").
            name = (
                ast.unparse(node.func) if isinstance(node.func, (ast.Name, ast.Attribute)) else ""
            )
            arg = node.args[0]
            if (
                name in {"import_module", "importlib.import_module", "__import__"}
                and isinstance(arg, ast.Constant)
                and isinstance(arg.value, str)
            ):
                yield node.lineno, arg.value


def check(root: Path) -> int:
    errors = 0
    scanned = 0
    for package, forbidden in FORBIDDEN.items():
        for path in sorted((root / "packages" / package / "src").rglob("*.py")):
            scanned += 1
            try:
                tree = ast.parse(path.read_bytes(), filename=str(path))
            except SyntaxError as exc:
                print(f"{path.relative_to(root)}:{exc.lineno}: {exc.msg}", file=sys.stderr)
                errors += 1
                continue
            for line, module in imports(tree):
                if module.partition(".")[0] in forbidden:
                    print(
                        f"{path.relative_to(root)}:{line}: {package} must not import {module}. "
                        "Move the dependency to the consumer or inject it.",
                        file=sys.stderr,
                    )
                    errors += 1
    print(f"package boundaries: {scanned} files, {errors} errors")
    return int(bool(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    sys.exit(check(parser.parse_args().root))
