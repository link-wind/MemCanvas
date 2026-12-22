"""Model IDs shared by Antigravity discovery and both launch protocols."""

import re

LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
_SUFFIX = re.compile(r"(.+)([-:])(" + "|".join(LEVELS) + ")")


def variant(model: str) -> tuple[str, str, str] | None:
    match = _SUFFIX.fullmatch(model)
    return match.groups() if match else None
