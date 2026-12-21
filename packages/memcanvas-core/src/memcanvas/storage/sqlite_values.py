"""Value conversions shared across SQLite repositories."""

from __future__ import annotations

import re
from datetime import datetime

from memcanvas.domain.models import (
    NodeRef,
    utc_now,
)

_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_\u4e00-\u9fff]+")


def _dt_to_iso(dt: datetime) -> str:
    return dt.isoformat()


def _iso_to_dt(raw: str | None) -> datetime:
    if not raw or not isinstance(raw, str):
        return utc_now()
    return datetime.fromisoformat(raw)


def _freeze_ref(ref_uri: str, canvas_id: str, version: int) -> str:
    """Pin intra-canvas HEAD refs to the newly created immutable snapshot version."""
    ref = NodeRef.parse(ref_uri)
    if ref.canvas_id == canvas_id and ref.version is None:
        return NodeRef(canvas_id=canvas_id, node_id=ref.node_id, version=version).to_uri()
    return ref.to_uri()


def _sanitize_fts_query(query: str) -> str | None:
    tokens = _FTS_TOKEN_RE.findall(query)
    if not tokens:
        return None
    # Quote each token to prevent FTS5 operator syntax errors and join with OR for recall.
    unique_tokens = list(dict.fromkeys(tokens))[:24]
    return " OR ".join(f'"{tok}"' for tok in unique_tokens)
