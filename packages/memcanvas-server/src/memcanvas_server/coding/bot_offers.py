"""Parse a single, explicitly fenced suggestion without executing any actions."""

import json
import re

from pydantic import Field

from .bot_templates import BotPersona, SafeText
from .driver import CodingAgentId

_FENCE = re.compile(
    r"^ {0,3}```memcanvas-bot-offer[ \t]*\r?\n(.*?)^ {0,3}```[ \t]*\r?$", re.M | re.S
)


class BotOffer(BotPersona):
    name: SafeText = Field(min_length=1, max_length=64, pattern=r"\S")
    soul_markdown: SafeText = Field("", max_length=2000)
    default_agent: CodingAgentId | None = None
    default_model: SafeText | None = Field(None, max_length=128)
    default_effort: SafeText | None = Field(None, max_length=64, pattern=r"^[\w.-]+$")


def _unique_fields(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Duplicate offer fields")
    return values


def extract_bot_offer(text: str) -> dict | None:
    match = _FENCE.search(text)
    if not match or len(match[1]) > 65536 or _FENCE.search(text, match.end()):
        return None
    try:
        data = json.loads(match[1], object_pairs_hook=_unique_fields)
        return BotOffer.model_validate(data, strict=True).model_dump(exclude_unset=True)
    except (ValueError, RecursionError):
        return None
