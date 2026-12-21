"""Run with uv run --frozen --no-group research python scripts/export_openapi.py."""

import argparse
import json
import tempfile
from pathlib import Path

from memcanvas_server.app import create_app

ROOT = Path(__file__).resolve().parents[1]


def export() -> str:
    with tempfile.TemporaryDirectory(prefix="memcanvas-contract-") as directory:
        app = create_app(Path(directory) / "empty", workspaces_root=directory)
        try:
            return json.dumps(app.openapi(), ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        finally:
            app.state.memcanvas.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "packages/memcanvas-server/openapi.json"
    )
    parser.parse_args().output.write_text(export(), encoding="utf-8")
