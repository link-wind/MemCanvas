"""Compare both checked-in contracts to an isolated export, never rewriting the checkout."""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path


def main(root: Path) -> int:
    scripts = root / "scripts"
    with tempfile.TemporaryDirectory() as tmp:
        spec = Path(tmp) / "openapi.json"
        types = Path(tmp) / "schema.generated.ts"
        subprocess.run(
            [
                "uv",
                "run",
                "--frozen",
                "--no-group",
                "research",
                "python",
                scripts / "export_openapi.py",
                "--output",
                spec,
            ],
            cwd=root,
            check=True,
        )
        subprocess.run(["node", scripts / "gen_openapi_types.mjs", spec, types], check=True)
        stale = []
        for src, dest in (
            (spec, root / "packages/memcanvas-server/openapi.json"),
            (types, root / "apps/desktop/src/api/schema.generated.ts"),
        ):
            if not dest.exists() or dest.read_bytes() != src.read_bytes():
                stale.append(str(dest))
        if stale:
            print(
                "OpenAPI contract drift in "
                + ", ".join(stale)
                + "\nRun uv run --frozen --no-group research python scripts/export_openapi.py "
                "&& node scripts/gen_openapi_types.mjs",
                file=sys.stderr,
            )
            return 1
        print("OpenAPI and desktop contracts are in sync.")
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    sys.exit(main(parser.parse_args().root.resolve()))
