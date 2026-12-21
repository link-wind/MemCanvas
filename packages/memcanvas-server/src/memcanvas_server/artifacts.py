import re
import uuid
from pathlib import Path

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_artifact_filename(raw_name: str, default_ext: str = ".txt") -> str:
    """Produce a safe single-segment filename inside workspace/artifacts/."""
    base = Path(raw_name or f"artifact{default_ext}").name
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not cleaned:
        cleaned = f"artifact_{uuid.uuid4().hex[:6]}{default_ext}"
    if "." not in cleaned and default_ext:
        cleaned = f"{cleaned}{default_ext}"
    return cleaned
