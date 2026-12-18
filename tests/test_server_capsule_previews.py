"""HTTP contract for imported Capsule previews on the desktop canvas."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from memcanvas.domain.errors import NotFoundError
from memcanvas.domain.models import CapsuleContract, ContractCaveat, ContractClaim
from memcanvas_server.app import create_app


def test_canvas_detail_previews_the_imported_snapshot(tmp_path: Path) -> None:
    app = create_app(tmp_path / "workspace")
    with TestClient(app) as client:
        ws = app.state.memcanvas.workspace
        root = ws.canvas.create_canvas("human", "Root")
        sub = ws.canvas.create_canvas("human", "Playback")
        # A cross-canvas reference with the same node ID as a local endpoint.
        _, rev = ws.canvas.upsert_node(
            "human", root.id, expected_rev=0, node_id="core", kind="module", title="Root core"
        )
        _, root_rev = ws.canvas.commit_snapshot("human", root.id, expected_rev=rev)
        _, _, rev = ws.canvas.mutate_graph_batch(
            "human",
            sub.id,
            expected_rev=0,
            nodes=[
                {
                    "node_id": "limit",
                    "kind": "evidence",
                    "title": "Codec limit",
                    "metadata": {"zone": "unknown", "extension_point": 1},
                },
                {"node_id": "choice", "kind": "decision", "title": "Use native playback"},
                {
                    "node_id": "core",
                    "kind": "module",
                    "title": "Decoder",
                    "metadata": {"zone": "core", "extension_point": True},
                },
                {"node_id": "asset", "kind": "artifact", "title": "Sample"},
                {
                    "node_id": "api",
                    "kind": "module",
                    "title": "Player",
                    "content": "Start playback",
                    "progress": "verified",
                    "metadata": {"zone": "entry", "extension_point": "PlayerHook"},
                    "attachments": [
                        {"type": "doc", "title": "Guide", "uri": "guide.md"},
                        {"type": "code_ref", "title": "Player.start", "uri": "player.py"},
                        {"type": "code_ref", "title": "Player.stop", "uri": "player.py"},
                    ],
                },
                {"node_id": "old", "kind": "module", "title": "Legacy", "status": "archived"},
            ],
            links=[
                {
                    "edge_id": "decode",
                    "src_ref": f"{sub.id}@HEAD:api",
                    "dst_ref": f"{sub.id}@HEAD:core",
                    "relation": "depends_on",
                    "rationale": "Decodes frames",
                },
                {
                    "src_ref": f"{sub.id}@HEAD:api",
                    "dst_ref": f"{root.id}@v1:core",
                    "relation": "references",
                },
                {
                    "src_ref": f"{sub.id}@HEAD:limit",
                    "dst_ref": f"{sub.id}@HEAD:choice",
                    "relation": "qualifies",
                    "status": "archived",
                },
            ],
        )
        contract = CapsuleContract(
            purpose="Play video",
            exported_node_ids=["api", "choice"],
            key_claims=[ContractClaim(statement="Native codecs", evidence_node_ids=["limit"])],
            caveats_and_assumptions=[
                ContractCaveat(condition="Limited formats", source_node_ids=["limit"])
            ],
        )
        cap, rev = ws.service.pack_capsule("human", sub.id, contract, expected_rev=rev)
        ws.service.import_capsule("human", root.id, cap.id, expected_rev=root_rev)
        _, rev = ws.canvas.upsert_node(
            "human", sub.id, expected_rev=rev, node_id="api", kind="module", title="Player v2"
        )
        ws.canvas.commit_snapshot("human", sub.id, expected_rev=rev)

        response = client.get(f"/api/canvases/{root.id}")
        assert response.status_code == 200
        detail = response.json()
        assert detail["imported_capsules"] == {cap.id: cap.model_dump(mode="json")}
        defaults = {
            "content": "",
            "progress": None,
            "zone": None,
            "extension_point": None,
            "exported": False,
            "attachment_count": 0,
            "primary_code_ref": None,
        }
        assert detail["imported_capsule_previews"] == {
            cap.id: {
                "capsule_id": cap.id,
                "source_canvas_id": sub.id,
                "source_version": 1,
                "node_count": 5,
                "edge_count": 1,
                "nodes": [
                    {
                        "id": "api",
                        "kind": "module",
                        "title": "Player",
                        "content": "Start playback",
                        "progress": "verified",
                        "zone": "entry",
                        "extension_point": "PlayerHook",
                        "exported": True,
                        "attachment_count": 3,
                        "primary_code_ref": "Player.start",
                    },
                    {
                        **defaults,
                        "id": "core",
                        "kind": "module",
                        "title": "Decoder",
                        "zone": "core",
                        "extension_point": True,
                    },
                    {**defaults, "id": "asset", "kind": "artifact", "title": "Sample"},
                    {
                        **defaults,
                        "id": "choice",
                        "kind": "decision",
                        "title": "Use native playback",
                        "exported": True,
                    },
                    {**defaults, "id": "limit", "kind": "evidence", "title": "Codec limit"},
                ],
                "edges": [
                    {
                        "id": "decode",
                        "src_id": "api",
                        "dst_id": "core",
                        "relation": "depends_on",
                        "rationale": "Decodes frames",
                    }
                ],
            }
        }


def test_missing_snapshot_preserves_imported_capsule(tmp_path: Path) -> None:
    app = create_app(tmp_path / "workspace")
    with TestClient(app) as client:
        ws = app.state.memcanvas.workspace
        root = ws.canvas.create_canvas("human", "Root")
        sub = ws.canvas.create_canvas("human", "Playback")
        url = f"/api/canvases/{root.id}"
        assert client.get(url).json()["imported_capsule_previews"] == {}
        cap, _ = ws.service.pack_capsule(
            "human", sub.id, CapsuleContract(purpose="Playback"), expected_rev=0
        )
        ws.service.import_capsule("human", root.id, cap.id, expected_rev=0)
        with patch.object(ws.store, "get_snapshot", side_effect=NotFoundError("Missing snapshot")):
            response = client.get(url)
        assert response.status_code == 200
        assert response.json()["imported_capsules"] == {cap.id: cap.model_dump(mode="json")}
        assert response.json()["imported_capsule_previews"] == {}
