"""Freeze effective source line counts. Split files before lowering their ceilings."""

import argparse
import json
import os
import re
import subprocess
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path("config/ratchets/max-lines.baseline")
SCOPES = ("packages", "apps/desktop/src", "apps/desktop/e2e", "tests")
IGNORE = {"node_modules", "dist", "target", "__pycache__", "research"}
BYPASS = re.compile(
    r"\bratchet-disable\b|\b(?:eslint|oxlint)-disable\b(?:(?!--).)*?\bmax-lines\b", re.I
)


def budget(path: Path) -> int:
    if (path.suffix == ".py" and path.name.startswith("test_")) or path.stem.endswith(
        (".spec", ".test")
    ):
        return 800
    return 400 if path.suffix == ".tsx" else 350


def sources(root: Path):
    for scope in SCOPES:
        for directory, dirs, files in os.walk(root / scope):
            dirs[:] = [name for name in dirs if name not in IGNORE]
            for name in files:
                path = Path(directory, name)
                if ".generated." not in name and path.suffix in {
                    ".py",
                    ".ts",
                    ".tsx",
                    ".mts",
                    ".cts",
                }:
                    yield path.relative_to(root)


def python_metrics(path: Path):
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    comments = []
    for token in tokenize.generate_tokens(iter(lines).__next__):
        if token.type == tokenize.COMMENT:
            row, col = token.start
            lines[row - 1] = lines[row - 1][:col]
            comments.append(token.string)
    return sum(bool(line.strip()) for line in lines), comments


def measure(root: Path):
    paths = list(sources(root))
    metrics = {p.as_posix(): python_metrics(root / p) for p in paths if p.suffix == ".py"}
    typescript = [p.as_posix() for p in paths if p.suffix != ".py"]
    if typescript:
        result = subprocess.run(
            ["node", Path(__file__).with_name("typescript_lines.mjs")],
            cwd=root,
            input=json.dumps(typescript),
            text=True,
            stdout=subprocess.PIPE,
            check=True,
        )
        metrics.update(json.loads(result.stdout))
    return metrics


def check(root: Path, prune: bool) -> int:
    baseline = root / BASELINE
    limits = {}
    if baseline.exists():
        for line in baseline.read_text().splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            name, ceiling = line.rsplit(maxsplit=1)
            limits[name] = int(ceiling)
    kept = {}
    errors = []
    metrics = measure(root)
    for name, (count, comments) in sorted(metrics.items()):
        if any(BYPASS.search(comment) for comment in comments):
            errors.append(f"{name}: remove ratchet bypass comment")
        limit = budget(Path(name))
        ceiling = limits.get(name, limit)
        if count > ceiling:
            errors.append(
                f"{name}: {count} effective lines > {ceiling}. Split into focused modules."
            )
        if name in limits and count > limit:
            kept[name] = min(count, ceiling)
    if prune and kept != limits:
        baseline.write_text("".join(f"{name} {limit}\n" for name, limit in kept.items()))
    for message in errors:
        print(message, file=sys.stderr)
    print(f"max-lines: {len(metrics)} files, {len(kept)} grandfathered, {len(errors)} errors")
    return int(bool(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    sys.exit(check(args.root, args.prune))
