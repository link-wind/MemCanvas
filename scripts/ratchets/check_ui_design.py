#!/usr/bin/env python3
"""Enforce MemCanvas UI design-system ratchets (frozen CSS list & raw hex ceiling)."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path("config/ratchets/ui-design.baseline")

# Legacy CSS files allowed while migrating to Tailwind + components/ui primitives.
# New features must compose components/ui primitives and app.css tokens — never add a new CSS file.
ALLOWED_CSS = {
    "apps/desktop/src/styles/app.css",
    "apps/desktop/src/features/bots/desk.css",
    "apps/desktop/src/features/chat/chat-tokens.css",
    "apps/desktop/src/features/chat/composer/composer.css",
    "apps/desktop/src/features/coordination/coordination.css",
    "apps/desktop/src/features/settings/settings.css",
}

# Token source and intentional domain/data visualizations exempt from raw-hex check.
RAW_HEX_EXEMPT = {
    "apps/desktop/src/styles/app.css",
    "apps/desktop/src/features/canvas/canvasColors.ts",
    "apps/desktop/src/features/canvas/CanvasMiniMap.tsx",
    "apps/desktop/src/features/canvas/edgeGeometry.ts",
    "apps/desktop/src/features/canvas/SmartAvoidEdge.tsx",
}

HEX_RE = re.compile(r"(?<![&\w-])#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b")


def load_baseline(path: Path) -> dict[str, int]:
    if not path.is_file():
        return {}
    entries: dict[str, int] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        rel, count = line.rsplit(" ", 1)
        entries[rel] = int(count)
    return entries


def save_baseline(path: Path, entries: dict[str, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{rel} {count}" for rel, count in sorted(entries.items()) if count > 0]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def scan_raw_hex(root: Path) -> tuple[list[str], dict[str, int]]:
    src = root / "apps/desktop/src"
    if not src.is_dir():
        return [], {}
    new_css: list[str] = []
    counts: dict[str, int] = {}
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if path.suffix == ".css":
            if rel not in ALLOWED_CSS:
                new_css.append(rel)
        if path.suffix not in {".ts", ".tsx", ".css"}:
            continue
        if ".test." in path.name or ".generated." in path.name or rel in RAW_HEX_EXEMPT:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        # Ignore full-line comments
        hits = 0
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("//") or stripped.startswith("/*") or stripped.startswith("*"):
                continue
            hits += len(HEX_RE.findall(line))
        if hits:
            counts[rel] = hits
    return new_css, counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--init", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    baseline_path = root / BASELINE
    new_css, counts = scan_raw_hex(root)
    if args.init:
        save_baseline(baseline_path, counts)
        print(f"ui design baseline initialized: {len(counts)} files, {sum(counts.values())} hex hits")
        return 0
    baseline = load_baseline(baseline_path)
    errors: list[str] = []
    for rel in new_css:
        errors.append(
            f"{rel}: new stylesheet forbidden. Compose components/ui primitives and app.css tokens."
        )
    for rel, count in sorted(counts.items()):
        limit = baseline.get(rel, 0)
        if count > limit:
            errors.append(
                f"{rel}: {count} raw #hex literal(s) > baseline {limit}. Use semantic CSS tokens."
            )
    if args.prune and not errors:
        pruned = {rel: min(limit, counts.get(rel, 0)) for rel, limit in baseline.items() if counts.get(rel, 0) > 0}
        save_baseline(baseline_path, pruned)
        baseline = pruned
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1
    print(
        f"ui design: {len(ALLOWED_CSS)} CSS allowlisted, "
        f"{len(counts)} files with legacy hex ({sum(counts.values())} total), 0 errors"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
