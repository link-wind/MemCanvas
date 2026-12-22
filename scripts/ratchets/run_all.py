#!/usr/bin/env python3
"""Run architecture checks from any directory, optionally requiring a desktop build."""

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--require-dist", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    root = args.root.resolve()
    shared = ["--root", str(root)]
    shrink = ["--prune"] if args.prune else []
    checks = [
        [sys.executable, SCRIPTS / "check_max_lines.py", *shared, *shrink],
        ["node", SCRIPTS / "check_frontend_boundaries.mjs", *shared, *shrink],
        [sys.executable, SCRIPTS / "check_package_boundaries.py", *shared],
        [sys.executable, SCRIPTS / "check_ui_design.py", *shared, *shrink],
    ]
    if (root / "packages/memcanvas-server").is_dir() or root == ROOT:
        checks.append([sys.executable, SCRIPTS / "check_openapi_sync.py", *shared])
    desktop = root / "apps/desktop"
    if (desktop / "dist").is_dir():
        checks.append(["node", desktop / "e2e/check-chat-bundle.mjs"])
    elif args.require_dist:
        parser.error("Missing apps/desktop/dist. Run npm --prefix apps/desktop run build first.")
    else:
        print("Skipping chat bundle audit (no apps/desktop/dist).", flush=True)
    failed = []
    for command in checks:
        if subprocess.run(command, cwd=root, check=False).returncode:
            failed.append(Path(command[1]).name)
    if failed:
        print("Failed: " + ", ".join(failed), file=sys.stderr)
        return 1
    print(f"Passed {len(checks)}/{len(checks)} architecture checks.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
