"""Multimodal artifact & local code reference fingerprinting and drift detection."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from memcanvas.domain.models import Attachment

MAX_CODE_REF_BYTES = 5 * 1024 * 1024


def default_allowed_code_roots(base_dir: Path | None = None) -> list[Path] | None:
    """Return workspace + explicitly configured code roots for safe code_ref resolution."""
    roots: list[Path] = []
    if base_dir is not None:
        roots.append(base_dir.expanduser().resolve())
    extra_env = os.environ.get("MEMCANVAS_ALLOWED_CODE_ROOTS", "").strip()
    if extra_env:
        for raw in extra_env.split(os.pathsep):
            cleaned = raw.strip()
            if cleaned:
                roots.append(Path(cleaned).expanduser().resolve())
    return roots or None


def resolve_code_ref_path(
    uri: str,
    *,
    base_dir: Path | None = None,
    allowed_roots: Sequence[Path] | None = None,
) -> Path:
    """Resolve a local code_ref URI while enforcing optional workspace root confinement."""
    cleaned = uri.strip()
    if cleaned.startswith("file://"):
        cleaned = cleaned.removeprefix("file://")
    # Strip trailing #L10-L20 anchor if embedded in URI
    if "#" in cleaned:
        cleaned = cleaned.split("#", 1)[0]
    path = Path(cleaned).expanduser()
    if not path.is_absolute() and base_dir is not None:
        path = (base_dir / path).resolve()
    else:
        path = path.resolve()
    if allowed_roots is not None:
        resolved_roots = [r.expanduser().resolve() for r in allowed_roots]
        if not any(path.is_relative_to(root) for root in resolved_roots):
            raise PermissionError(
                f"Code reference '{uri}' resolves outside allowed workspace roots."
            )
    return path


def _read_text_bounded(resolved: Path, *, max_bytes: int = MAX_CODE_REF_BYTES) -> str:
    size = resolved.stat().st_size
    if size > max_bytes:
        raise ValueError(
            f"Code reference '{resolved.name}' exceeds {max_bytes // (1024 * 1024)} MiB limit."
        )
    return resolved.read_text(encoding="utf-8", errors="replace")


def _slice_lines(
    lines: list[str],
    line_start: int | None,
    line_end: int | None,
) -> tuple[list[str], int, int]:
    total = len(lines)
    if total == 0:
        return [], 1, 0
    start = max(1, line_start or 1)
    end = min(total, line_end or total)
    if end < start:
        end = start
    return lines[start - 1 : end], start, end


def compute_code_ref_fingerprint(
    path: str | Path,
    line_start: int | None = None,
    line_end: int | None = None,
    *,
    base_dir: Path | None = None,
    allowed_roots: Sequence[Path] | None = None,
) -> tuple[str, str, int]:
    """Compute SHA-256 fingerprint and compact excerpt for a local file or 1-based line slice."""
    resolved = resolve_code_ref_path(
        str(path),
        base_dir=base_dir,
        allowed_roots=allowed_roots,
    )
    text = _read_text_bounded(resolved)
    lines = text.splitlines()
    selected, _s, _e = _slice_lines(lines, line_start, line_end)
    payload = "\n".join(selected).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    excerpt = "\n".join(selected[:8])[:480]
    return digest, excerpt, len(lines)


def hydrate_code_ref_attachment(
    attachment: Attachment,
    *,
    base_dir: Path | None = None,
    allowed_roots: Sequence[Path] | None = None,
) -> Attachment:
    """Auto-populate sha256 and snippet excerpt for a code_ref when the local file exists."""
    if attachment.type != "code_ref":
        return attachment
    if attachment.sha256 and attachment.excerpt:
        return attachment
    try:
        digest, excerpt, total_lines = compute_code_ref_fingerprint(
            attachment.uri,
            attachment.line_start,
            attachment.line_end,
            base_dir=base_dir,
            allowed_roots=allowed_roots,
        )
    except (OSError, PermissionError, ValueError):
        return attachment
    meta = dict(attachment.metadata)
    meta.setdefault("total_lines", total_lines)
    return attachment.model_copy(
        update={
            "sha256": attachment.sha256 or digest,
            "excerpt": attachment.excerpt or excerpt,
            "metadata": meta,
        }
    )


def read_code_ref_preview(
    uri: str,
    *,
    line_start: int | None = None,
    line_end: int | None = None,
    base_dir: Path | None = None,
    allowed_roots: Sequence[Path] | None = None,
    max_lines: int = 200,
) -> dict[str, Any]:
    """Safely read a local code file slice and compute its live SHA-256 hash."""
    resolved = resolve_code_ref_path(uri, base_dir=base_dir, allowed_roots=allowed_roots)
    if not resolved.exists() or not resolved.is_file():
        return {
            "exists": False,
            "resolved_path": str(resolved),
            "line_start": line_start or 1,
            "line_end": line_end or 0,
            "total_lines": 0,
            "content": "",
            "sha256": None,
        }
    text = _read_text_bounded(resolved)
    lines = text.splitlines()
    selected, start, end = _slice_lines(lines, line_start, line_end)
    digest = hashlib.sha256("\n".join(selected).encode("utf-8")).hexdigest()
    truncated = len(selected) > max_lines
    shown = selected[:max_lines]
    return {
        "exists": True,
        "resolved_path": str(resolved),
        "line_start": start,
        "line_end": start + len(shown) - 1 if shown else end,
        "total_lines": len(lines),
        "truncated": truncated,
        "content": "\n".join(shown),
        "sha256": digest,
    }


def check_code_ref_drift(
    attachment: Attachment,
    *,
    base_dir: Path | None = None,
    allowed_roots: Sequence[Path] | None = None,
) -> dict[str, Any]:
    """Check whether a mounted code_ref has drifted from its recorded SHA-256 hash."""
    try:
        resolved = resolve_code_ref_path(
            attachment.uri, base_dir=base_dir, allowed_roots=allowed_roots
        )
    except PermissionError:
        return {
            "status": "missing",
            "current_sha256": None,
            "expected_sha256": attachment.sha256,
            "resolved_path": attachment.uri,
        }
    if not resolved.exists() or not resolved.is_file():
        return {
            "status": "missing",
            "current_sha256": None,
            "expected_sha256": attachment.sha256,
            "resolved_path": str(resolved),
        }
    if not attachment.sha256:
        return {
            "status": "untracked",
            "current_sha256": None,
            "expected_sha256": None,
            "resolved_path": str(resolved),
        }
    try:
        current_sha, _, _ = compute_code_ref_fingerprint(
            resolved,
            attachment.line_start,
            attachment.line_end,
            allowed_roots=allowed_roots,
        )
    except (OSError, PermissionError, ValueError):
        return {
            "status": "missing",
            "current_sha256": None,
            "expected_sha256": attachment.sha256,
            "resolved_path": str(resolved),
        }
    return {
        "status": "ok" if current_sha == attachment.sha256 else "stale",
        "current_sha256": current_sha,
        "expected_sha256": attachment.sha256,
        "resolved_path": str(resolved),
    }
