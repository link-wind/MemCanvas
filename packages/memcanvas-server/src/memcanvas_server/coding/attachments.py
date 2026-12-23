"""Workspace-scoped multimodal composer attachments and CLI payload builders."""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from memcanvas.domain.errors import InvalidReferenceError, NotFoundError
from pydantic import BaseModel, Field

AttachmentKind = Literal["image", "text", "file"]

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_FILE_BYTES = 25 * 1024 * 1024
INLINE_TEXT_LIMIT = 16 * 1024
PREVIEW_TEXT_LIMIT = 2000

_ID_RE = re.compile(r"^att_[0-9a-f]{16}$")
_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._\-\u4e00-\u9fff ]+")
_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
_TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".toml", ".xml", ".csv", ".log",
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".css", ".html", ".sql", ".sh",
    ".rs", ".go", ".java", ".kt", ".swift", ".c", ".h", ".cpp", ".hpp", ".rb", ".php", ".env",
}


class ComposerAttachmentRef(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str | None = None
    media_type: str | None = None
    size_bytes: int | None = None
    kind: AttachmentKind | None = None


class ComposerAttachment(BaseModel):
    id: str
    name: str
    media_type: str
    size_bytes: int
    kind: AttachmentKind
    url: str
    preview_text: str | None = None
    line_count: int | None = None
    created_at: str


@dataclass(frozen=True)
class ResolvedAttachment:
    id: str
    name: str
    media_type: str
    size_bytes: int
    kind: AttachmentKind
    path: Path
    preview_text: str | None = None
    line_count: int | None = None


def _attachments_dir(ws_dir: Path) -> Path:
    root = (ws_dir / ".memcanvas" / "attachments").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _validate_id(attachment_id: str) -> str:
    if not _ID_RE.fullmatch(attachment_id):
        raise InvalidReferenceError("Invalid composer attachment ID.")
    return attachment_id


def _sanitize_name(raw_name: str | None, fallback_ext: str) -> str:
    leaf = Path(raw_name or f"attachment{fallback_ext}").name
    cleaned = _SAFE_NAME_RE.sub("_", leaf).strip(" .")
    if not cleaned:
        cleaned = f"attachment{fallback_ext}"
    return cleaned[:120]


def _classify(name: str, content_type: str | None, data: bytes) -> tuple[AttachmentKind, str]:
    ext = Path(name).suffix.lower()
    guessed = mimetypes.guess_type(name)[0]
    mime = (content_type or "").split(";")[0].strip().lower()
    if mime in {"", "application/octet-stream"} and guessed:
        mime = guessed.lower()
    if not mime:
        mime = "application/octet-stream"
    if mime in _IMAGE_MIMES:
        return "image", mime
    if (
        mime.startswith("text/") or mime in {"application/json", "application/xml"}
        or ext in _TEXT_EXTS
    ):
        return "text", mime if mime != "application/octet-stream" else "text/plain"
    # Fallback UTF-8 check for extensionless text snippets.
    if b"\x00" not in data[:4096]:
        try:
            data[:4096].decode("utf-8")
            if mime == "application/octet-stream" and not ext:
                return "text", "text/plain"
        except UnicodeDecodeError:
            pass
    return "file", mime


def _safe_ext(name: str, media_type: str) -> str:
    ext = Path(name).suffix.lower()
    if ext and re.fullmatch(r"\.[a-z0-9]{1,10}", ext):
        return ext
    guessed = mimetypes.guess_extension(media_type) or ""
    return guessed if re.fullmatch(r"\.[a-z0-9]{1,10}", guessed) else ".bin"


def store_attachment(
    ws_dir: Path,
    canvas_id: str,
    *,
    filename: str | None,
    content_type: str | None,
    data: bytes,
) -> ComposerAttachment:
    if not data:
        raise InvalidReferenceError("Attachment file is empty.")
    kind, media_type = _classify(filename or "", content_type, data)
    limit = MAX_IMAGE_BYTES if kind == "image" else MAX_FILE_BYTES
    if len(data) > limit:
        mb = limit // (1024 * 1024)
        raise InvalidReferenceError(f"Attachment exceeds the {mb} MiB size limit.")
    ext = _safe_ext(filename or "", media_type)
    name = _sanitize_name(filename, ext)
    attachment_id = f"att_{uuid.uuid4().hex[:16]}"
    stored_name = f"{attachment_id}{ext}"
    directory = _attachments_dir(ws_dir)
    blob_path = (directory / stored_name).resolve()
    if not blob_path.is_relative_to(directory):
        raise InvalidReferenceError("Unsafe attachment storage path.")
    blob_path.write_bytes(data)

    preview_text: str | None = None
    line_count: int | None = None
    if kind == "text":
        decoded = data.decode("utf-8", errors="replace")
        line_count = decoded.count("\n") + 1
        preview_text = decoded[:PREVIEW_TEXT_LIMIT]

    created_at = datetime.now(UTC).isoformat()
    meta = {
        "id": attachment_id,
        "name": name,
        "media_type": media_type,
        "size_bytes": len(data),
        "kind": kind,
        "stored_name": stored_name,
        "preview_text": preview_text,
        "line_count": line_count,
        "created_at": created_at,
    }
    meta_path = directory / f"{attachment_id}.json"
    tmp_path = directory / f".{attachment_id}.json.tmp"
    tmp_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(meta_path)
    return ComposerAttachment(
        id=attachment_id,
        name=name,
        media_type=media_type,
        size_bytes=len(data),
        kind=kind,
        url=f"/api/canvases/{canvas_id}/composer-attachments/{attachment_id}",
        preview_text=preview_text,
        line_count=line_count,
        created_at=created_at,
    )


def load_attachment(ws_dir: Path, attachment_id: str) -> ResolvedAttachment:
    aid = _validate_id(attachment_id)
    directory = _attachments_dir(ws_dir)
    meta_path = (directory / f"{aid}.json").resolve()
    if not meta_path.is_relative_to(directory) or not meta_path.is_file():
        raise NotFoundError(f"Composer attachment '{aid}' not found.")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    blob_path = (directory / str(meta["stored_name"])).resolve()
    if not blob_path.is_relative_to(directory) or not blob_path.is_file():
        raise NotFoundError(f"Composer attachment file for '{aid}' is missing.")
    return ResolvedAttachment(
        id=aid,
        name=str(meta["name"]),
        media_type=str(meta["media_type"]),
        size_bytes=int(meta["size_bytes"]),
        kind=meta["kind"],
        path=blob_path,
        preview_text=meta.get("preview_text"),
        line_count=meta.get("line_count"),
    )


def delete_attachment(ws_dir: Path, attachment_id: str) -> bool:
    aid = _validate_id(attachment_id)
    directory = _attachments_dir(ws_dir)
    meta_path = (directory / f"{aid}.json").resolve()
    if not meta_path.is_relative_to(directory) or not meta_path.is_file():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        blob_path = (directory / str(meta.get("stored_name", ""))).resolve()
        if blob_path.is_relative_to(directory) and blob_path.is_file():
            blob_path.unlink(missing_ok=True)
    finally:
        meta_path.unlink(missing_ok=True)
    return True


def resolve_attachments(
    ws_dir: Path, refs: list[ComposerAttachmentRef | dict[str, Any]] | None
) -> list[ResolvedAttachment]:
    if not refs:
        return []
    resolved: list[ResolvedAttachment] = []
    seen: set[str] = set()
    for item in refs:
        aid = item.id if isinstance(item, ComposerAttachmentRef) else str(item.get("id", ""))
        if aid in seen:
            continue
        seen.add(aid)
        resolved.append(load_attachment(ws_dir, aid))
    return resolved


def format_attachments_section(attachments: list[ResolvedAttachment]) -> str:
    if not attachments:
        return ""
    lines = ["## Attached Files & Context", ""]
    for att in attachments:
        lines.append(
            f"- **{att.name}** (`{att.kind}`, `{att.media_type}`, {att.size_bytes} bytes) "
            f"— `{att.path}`"
        )
        if att.kind == "text":
            raw = att.path.read_bytes()
            text = raw[:INLINE_TEXT_LIMIT].decode("utf-8", errors="replace")
            truncated = len(raw) > INLINE_TEXT_LIMIT
            lines.append("```text")
            lines.append(text.rstrip())
            if truncated:
                lines.append("... (truncated; read full file at path above)")
            lines.append("```")
    return "\n".join(lines) + "\n"


def codex_turn_input(prompt: str, attachments: list[ResolvedAttachment]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for att in attachments:
        if att.kind == "image":
            items.append({"type": "localImage", "path": str(att.path)})
    return items


def codex_exec_image_args(attachments: list[ResolvedAttachment]) -> list[str]:
    args: list[str] = []
    for att in attachments:
        if att.kind == "image":
            args.extend(["-i", str(att.path)])
    return args


def claude_user_content(
    prompt: str, attachments: list[ResolvedAttachment]
) -> str | list[dict[str, Any]]:
    images = [att for att in attachments if att.kind == "image"]
    if not images:
        return prompt
    blocks: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for att in images:
        b64 = base64.b64encode(att.path.read_bytes()).decode("ascii")
        blocks.append(
            {
                "type": "image",
                "source": {"type": "base64", "media_type": att.media_type, "data": b64},
            }
        )
    return blocks


def acp_prompt_blocks(prompt: str, attachments: list[ResolvedAttachment]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for att in attachments:
        if att.kind == "image":
            b64 = base64.b64encode(att.path.read_bytes()).decode("ascii")
            blocks.append({"type": "image", "mimeType": att.media_type, "data": b64})
    return blocks


def restored_attachments(directory: Path, run) -> list[dict[str, Any]]:
    result = []
    for ref in run.config.get("attachments") or []:
        try:
            item = load_attachment(directory, ref["id"])
            if item.path.stat().st_size != item.size_bytes:
                continue
            metadata = _attachments_dir(directory) / f"{item.id}.json"
            saved = ComposerAttachment(
                **json.loads(metadata.read_text(encoding="utf-8")),
                url=f"/api/canvases/{run.canvas_id}/composer-attachments/{item.id}",
            )
            if saved.id == item.id:
                result.append(saved.model_dump())
        except (InvalidReferenceError, NotFoundError, OSError, ValueError, KeyError, TypeError):
            continue
    return result
