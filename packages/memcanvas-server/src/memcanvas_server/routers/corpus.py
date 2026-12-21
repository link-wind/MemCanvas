from __future__ import annotations

import asyncio
import hashlib
import mimetypes
import uuid
from datetime import UTC, datetime
from math import sumprod
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    File,
    HTTPException,
    UploadFile,
)
from fastapi.responses import FileResponse
from memcanvas.domain.models import AttachmentType
from memcanvas.engine.artifacts import read_code_ref_preview

from memcanvas_server.artifacts import sanitize_artifact_filename
from memcanvas_server.contracts import artifacts, workspace
from memcanvas_server.ingestion import ingest_markdown_text, ingest_pdf_bytes
from memcanvas_server.routers.common import (
    _MAX_UPLOAD_BYTES,
    _read_upload_limited,
    _try_get_hybrid_embedder,
)
from memcanvas_server.schemas import (
    CodePreviewRequest,
    SearchCorpusRequest,
)
from memcanvas_server.state import ServerState


def router(state: ServerState) -> APIRouter:
    api = APIRouter()

    @api.get(
        "/api/artifacts",
        response_model=None,
        responses={200: {"model": list[workspace.WorkspaceArtifactItem]}},
    )
    def list_workspace_artifacts() -> list[dict[str, Any]]:
        artifacts_dir = state.workspace_dir / "artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        items: list[dict[str, Any]] = []
        for entry in sorted(artifacts_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not entry.is_file() or entry.name.startswith("."):
                continue
            mime, _ = mimetypes.guess_type(entry.name)
            stat = entry.stat()
            suffix = entry.suffix.lower()
            code_exts = {
                ".py",
                ".ts",
                ".tsx",
                ".js",
                ".jsx",
                ".go",
                ".rs",
                ".java",
                ".swift",
                ".dart",
                ".css",
            }
            att_type: AttachmentType = (
                "image"
                if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
                else "html"
                if suffix in {".html", ".htm"}
                else "code_ref"
                if suffix in code_exts
                else "doc"
            )
            items.append(
                {
                    "name": entry.name,
                    "uri": f"artifacts/{entry.name}",
                    "type": att_type,
                    "mime_type": mime or "application/octet-stream",
                    "size_bytes": stat.st_size,
                    "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
                    "preview_url": f"/api/artifacts/raw/{entry.name}",
                }
            )
        return items

    @api.post("/api/artifacts/upload")
    async def upload_workspace_artifact(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        raw = await _read_upload_limited(file, _MAX_UPLOAD_BYTES)
        artifacts_dir = state.workspace_dir / "artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        filename = sanitize_artifact_filename(file.filename or "artifact.bin", default_ext="")
        target = artifacts_dir / filename
        if target.exists():
            filename = f"{target.stem}_{uuid.uuid4().hex[:6]}{target.suffix}"
            target = artifacts_dir / filename
        target.write_bytes(raw)
        sha256 = hashlib.sha256(raw).hexdigest()
        mime, _ = mimetypes.guess_type(filename)
        mime_type = file.content_type or mime or "application/octet-stream"
        suffix = target.suffix.lower()
        img_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
        code_exts = {
            ".py",
            ".ts",
            ".tsx",
            ".js",
            ".jsx",
            ".go",
            ".rs",
            ".java",
            ".swift",
            ".dart",
            ".css",
        }
        att_type: AttachmentType = (
            "image"
            if (mime_type.startswith("image/") or suffix in img_exts)
            else "html"
            if suffix in {".html", ".htm"}
            else "code_ref"
            if suffix in code_exts
            else "doc"
        )
        return {
            "name": filename,
            "title": Path(file.filename or filename).name,
            "uri": f"artifacts/{filename}",
            "type": att_type,
            "mime_type": mime_type,
            "sha256": sha256,
            "size_bytes": len(raw),
            "preview_url": f"/api/artifacts/raw/{filename}",
        }

    @api.get("/api/artifacts/raw/{filename:path}")
    def serve_workspace_artifact(filename: str) -> FileResponse:
        artifacts_root = (state.workspace_dir / "artifacts").resolve()
        candidate = (artifacts_root / filename).resolve()
        if not candidate.is_relative_to(artifacts_root) or not candidate.is_file():
            raise HTTPException(status_code=404, detail=f"Artifact '{filename}' not found")
        mime, _ = mimetypes.guess_type(candidate.name)
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        }
        suffix = candidate.suffix.lower()
        if suffix in {".html", ".htm"}:
            headers["Content-Security-Policy"] = (
                "sandbox allow-scripts; default-src 'none'; "
                "style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                "img-src data:; font-src data:; connect-src 'none'"
            )
        elif suffix in {".svg", ".xhtml", ".xml"}:
            headers["Content-Security-Policy"] = (
                "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
            )
        return FileResponse(candidate, media_type=mime, headers=headers)

    @api.post(
        "/api/attachments/code-preview",
        response_model=None,
        responses={200: {"model": workspace.CodePreviewResponse}},
    )
    def preview_code_attachment(req: CodePreviewRequest) -> dict[str, Any]:
        try:
            preview = read_code_ref_preview(
                req.uri,
                line_start=req.line_start,
                line_end=req.line_end,
                base_dir=state.workspace_dir,
                allowed_roots=state.allowed_code_roots(),
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        if not preview["exists"]:
            drift_status = "missing"
        elif not req.expected_sha256:
            drift_status = "untracked"
        else:
            drift_status = "ok" if preview["sha256"] == req.expected_sha256 else "stale"
        return {**preview, "drift_status": drift_status}

    # ------------------------------------------------------------------
    # Local Literature Corpus (PDF / Markdown / arXiv Ingestion & Provenance)
    # ------------------------------------------------------------------

    @api.get(
        "/api/corpus/documents",
        response_model=None,
        responses={200: {"model": list[artifacts.DocumentModel]}},
    )
    def list_documents() -> list[dict[str, Any]]:
        return [d.model_dump(mode="json") for d in state.workspace.store.list_documents()]

    @api.get("/api/corpus/documents/{doc_id}/file")
    def serve_document_file(doc_id: str) -> FileResponse:
        doc = state.workspace.store.get_document(doc_id)
        if not doc.file_path:
            raise HTTPException(status_code=404, detail=f"Document file for '{doc_id}' not found")
        corpus_root = (state.workspace_dir / "corpus").resolve()
        raw_path = Path(doc.file_path)
        unresolved = raw_path if raw_path.is_absolute() else (state.workspace_dir / raw_path)
        if unresolved.is_symlink():
            raise HTTPException(status_code=404, detail=f"Document file for '{doc_id}' not found")
        candidate = unresolved.resolve()
        if not candidate.is_relative_to(corpus_root) or not candidate.is_file():
            raise HTTPException(status_code=404, detail=f"Document file for '{doc_id}' not found")
        mime = (
            "application/pdf"
            if candidate.suffix.lower() == ".pdf"
            else (mimetypes.guess_type(candidate.name)[0] or "application/octet-stream")
        )
        return FileResponse(
            candidate,
            media_type=mime,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "private, max-age=60",
            },
        )

    @api.post("/api/corpus/upload")
    async def upload_document(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        filename = file.filename or "document.txt"
        raw = await _read_upload_limited(file, _MAX_UPLOAD_BYTES)
        corpus_dir = state.workspace_dir / "corpus"
        lower = filename.lower()
        if lower.endswith(".pdf"):
            doc, chunks = await asyncio.to_thread(
                ingest_pdf_bytes,
                state.workspace.store,
                corpus_dir,
                filename=filename,
                raw_bytes=raw,
            )
        else:
            text = raw.decode("utf-8", errors="replace")
            doc, chunks = await asyncio.to_thread(
                ingest_markdown_text,
                state.workspace.store,
                corpus_dir,
                title=Path(filename).stem,
                text=text,
                source_type="markdown" if lower.endswith(".md") else "text",
                filename=filename,
            )
        return {
            "document": doc.model_dump(mode="json"),
            "chunk_count": len(chunks),
        }

    @api.post(
        "/api/corpus/search",
        response_model=None,
        responses={200: {"model": artifacts.CorpusResults}},
    )
    def search_corpus(req: SearchCorpusRequest) -> dict[str, Any]:
        fts_hits = state.workspace.store.search_doc_chunks(
            req.query, doc_ids=req.doc_ids, limit=max(req.limit * 2, 20)
        )
        effective_mode = "fts"
        ranked = fts_hits

        if req.mode == "hybrid" and len(fts_hits) > 1:
            embedder = _try_get_hybrid_embedder(state)
            if embedder is not None:
                try:
                    texts = [c.text for _, c, _ in fts_hits]
                    q_vec = embedder.embed([req.query])[0]
                    d_vecs = embedder.embed(texts)
                    sims = [sumprod(v, q_vec) for v in d_vecs]
                    dense_order = sorted(range(len(sims)), key=sims.__getitem__, reverse=True)
                    dense_rank = {idx: rank + 1 for rank, idx in enumerate(dense_order)}

                    rrf_k = 60.0
                    fused: list[tuple[Any, Any, float]] = []
                    for fts_rank, (doc, chunk, _score) in enumerate(fts_hits, start=1):
                        d_rank = dense_rank.get(fts_rank - 1, len(fts_hits) + 1)
                        rrf_score = (1.0 / (rrf_k + fts_rank)) + (1.0 / (rrf_k + d_rank))
                        fused.append((doc, chunk, rrf_score))
                    fused.sort(key=lambda item: item[2], reverse=True)
                    ranked = fused
                    effective_mode = "hybrid_rrf"
                except Exception:
                    effective_mode = "fts"

        return {
            "mode": effective_mode,
            "hits": [
                {
                    "document": d.model_dump(mode="json"),
                    "chunk": c.model_dump(mode="json"),
                    "source_ref": c.source_ref,
                    "score": round(score, 4),
                }
                for d, c, score in ranked[: req.limit]
            ],
        }

    @api.get(
        "/api/corpus/resolve",
        response_model=None,
        responses={200: {"model": artifacts.ResolvedSourceRef}},
    )
    def resolve_source_ref(source_ref: str) -> dict[str, Any]:
        resolved = state.workspace.store.resolve_source_ref(source_ref)
        if resolved is None:
            raise HTTPException(
                status_code=404,
                detail=f"未在本地文献库中找到出处 '{source_ref}'",
            )
        doc, target, context_chunks = resolved
        return {
            "document": doc.model_dump(mode="json"),
            "target_chunk": target.model_dump(mode="json"),
            "context_chunks": [c.model_dump(mode="json") for c in context_chunks],
        }

    return api
