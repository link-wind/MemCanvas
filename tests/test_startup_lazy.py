import os
import subprocess
import sys
from pathlib import Path

import pytest


def test_pdf_import_waits_for_authorized_pdf_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    with (tmp_path / "sample.pdf").open("wb") as output:
        writer.write(output)

    # Keep fixture generation and imports from other tests out of the startup check.
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(sys.path))
    monkeypatch.setenv("HOME", str(tmp_path))
    subprocess.run([sys.executable, __file__, str(tmp_path)], check=True, timeout=30)


def _check_uploads(root: Path) -> None:
    from fastapi.testclient import TestClient
    from memcanvas_server import create_app

    app = create_app(
        root / "ws",
        auth_token="test",
        workspaces_root=root,
    )
    assert "pypdf" not in sys.modules

    url = "/api/corpus/upload"
    headers = {"Authorization": "Bearer test"}
    pdf = {"file": ("sample.pdf", (root / "sample.pdf").read_bytes(), "application/pdf")}
    with TestClient(app) as client:
        assert client.post(url, files=pdf).status_code == 401
        markdown = {"file": ("sample.md", b"# Note", "text/markdown")}
        assert client.post(url, headers=headers, files=markdown).status_code == 200
        assert "pypdf" not in sys.modules

        response = client.post(url, headers=headers, files=pdf)
        assert response.status_code == 200
        assert response.json()["chunk_count"] == 1
        assert "pypdf" in sys.modules


if __name__ == "__main__":
    _check_uploads(Path(sys.argv[1]))
