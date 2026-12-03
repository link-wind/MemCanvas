"""Load and de-identify official LongMemEval session metadata."""

from __future__ import annotations

import json
import random
import re
import shutil
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal, TypedDict
from urllib.request import urlopen

from memcanvas.domain.models import DocChunk
from memcanvas.engine.composition import estimate_tokens

DEFAULT_CACHE = Path(".cache/longmemeval")
DEFAULT_QUESTION_TYPES = ("knowledge-update", "multi-session")
DEFAULT_MAX_CHARS = 1600
DATASET_ROOT = "https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/main"
DATASET_FILES = {"s": "longmemeval_s_cleaned.json", "oracle": "longmemeval_oracle.json"}
Granularity = Literal["turn_window", "session"]
_WINDOW_UNITS = 390
_SUBWORD_SPANS = re.compile(r"[A-Za-z]+|[0-9]+|[^\s]")


class Turn(TypedDict):
    role: str
    content: str


@dataclass(frozen=True)
class LongMemEvalSession:
    opaque_id: str
    date: str
    turns: tuple[Turn, ...]


@dataclass(frozen=True)
class LongMemEvalTask:
    question_id: str
    question_type: str
    question: str
    answer: str
    question_date: str
    sessions: tuple[LongMemEvalSession, ...]
    chunks: tuple[DocChunk, ...]
    answer_opaque_ids: tuple[str, ...]


def ensure_longmemeval_cached(
    cache_dir: Path = DEFAULT_CACHE, split: str = "s", allow_download: bool = True
) -> Path:
    """Return the official split, publishing a downloaded file only after completion."""
    if split not in DATASET_FILES:
        raise ValueError(
            f"Unknown LongMemEval split {split!r}. Choose from {tuple(DATASET_FILES)}."
        )
    filename = DATASET_FILES[split]
    path = Path(cache_dir) / filename
    if path.is_file():
        return path
    url = f"{DATASET_ROOT}/{filename}"
    if not allow_download:
        raise FileNotFoundError(f"Missing LongMemEval cache {path}. Official file: {url}")

    path.parent.mkdir(parents=True, exist_ok=True)
    output = NamedTemporaryFile(dir=path.parent, prefix=f".{filename}.", delete=False)
    temporary = Path(output.name)
    try:
        with output, urlopen(url, timeout=120) as response:
            shutil.copyfileobj(response, output)
            length = response.headers.get("Content-Length")
            if length is not None and output.tell() != int(length):
                raise OSError(f"Incomplete download of {url}.")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def _subword_units(text: str) -> int:
    # Leave headroom for BGE's 512-token window. Dense punctuation and non-ASCII
    # text cost more than prose even at the same character count.
    units = 0
    for span in _SUBWORD_SPANS.finditer(text):
        token = span[0]
        if token.isascii():
            width = 2 if token.isdigit() else 3
            units += (len(token) + width - 1) // width
        else:
            units += len(unicodedata.normalize("NFD", token))
    return units


def _turn_parts(content: str, limit: int, unit_limit: int) -> Sequence[str]:
    """Split a long turn at whitespace when possible, retaining every character."""
    parts = []
    while content:
        end = min(limit, len(content))
        if _subword_units(content[:end]) > unit_limit:
            low, high = 1, end
            while low < high:
                middle = (low + high + 1) // 2
                if _subword_units(content[:middle]) <= unit_limit:
                    low = middle
                else:
                    high = middle - 1
            end = low
        if end == len(content):
            return [*parts, content]
        end = next((i for i in range(end, end // 2, -1) if content[i - 1].isspace()), end)
        parts.append(content[:end])
        content = content[end:]
    return [*parts, content]


def session_to_chunks(
    session: LongMemEvalSession,
    max_chars: int = DEFAULT_MAX_CHARS,
    *,
    granularity: Granularity = "turn_window",
) -> tuple[DocChunk, ...]:
    """Group whole turns when they fit and split oversized turns without dropping text."""
    header = f"[Date: {session.date}]"
    turns = [(f"{turn['role'].upper()}: ", turn["content"]) for turn in session.turns]
    if granularity == "session":
        texts = ["\n".join([header, *(prefix + body for prefix, body in turns)])]
    elif granularity == "turn_window":
        if max_chars <= len(header) + max((len(prefix) for prefix, _ in turns), default=0) + 1:
            raise ValueError("max_chars must leave room for the date, role and turn content.")
        texts = []
        current = header
        header_units = _subword_units(header)
        current_units = header_units
        for prefix, body in turns:
            limit = max_chars - len(header) - len(prefix) - 1
            prefix_units = _subword_units(prefix)
            for part in _turn_parts(body, limit, _WINDOW_UNITS - header_units - prefix_units):
                line = f"\n{prefix}{part}"
                line_units = prefix_units + _subword_units(part)
                if (
                    len(current) + len(line) > max_chars
                    or current_units + line_units > _WINDOW_UNITS
                ):
                    texts.append(current)
                    current = header
                    current_units = header_units
                current += line
                current_units += line_units
        texts.append(current)
    else:
        raise ValueError(f"Unknown chunk granularity {granularity!r}.")
    return tuple(
        DocChunk(
            doc_id=session.opaque_id,
            chunk_id=f"c{index}",
            text=text,
            token_count=estimate_tokens(text),
        )
        for index, text in enumerate(texts, 1)
    )


def _convert_task(
    raw: dict[str, Any], *, granularity: Granularity, max_chars: int
) -> LongMemEvalTask:
    rows = zip(
        raw["haystack_dates"], raw["haystack_session_ids"], raw["haystack_sessions"], strict=True
    )
    # Official dates use YYYY/MM/DD (weekday) HH:MM. Weekdays are display text.
    ordered = sorted(rows, key=lambda row: (row[0][:10], row[0][-5:]))
    sessions = []
    answer_ids = set(raw["answer_session_ids"])
    answer_opaque_ids = []
    for index, (date, original_id, raw_turns) in enumerate(ordered, 1):
        opaque_id = f"S-{index:03d}"
        turns = tuple(Turn(role=turn["role"], content=turn["content"]) for turn in raw_turns)
        sessions.append(LongMemEvalSession(opaque_id, date, turns))
        if original_id in answer_ids:
            answer_opaque_ids.append(opaque_id)
    if answer_ids.difference(raw["haystack_session_ids"]):
        raise ValueError(f"Unknown answer session for LongMemEval task {raw['question_id']!r}.")

    return LongMemEvalTask(
        question_id=raw["question_id"],
        question_type=raw["question_type"],
        question=raw["question"],
        answer=str(raw["answer"]),
        question_date=raw["question_date"],
        sessions=tuple(sessions),
        chunks=tuple(
            chunk
            for session in sessions
            for chunk in session_to_chunks(session, max_chars, granularity=granularity)
        ),
        answer_opaque_ids=tuple(answer_opaque_ids),
    )


def load_longmemeval_tasks(
    cache_dir: Path = DEFAULT_CACHE,
    split: str = "s",
    question_types: Sequence[str] = DEFAULT_QUESTION_TYPES,
    limit: int = 40,
    seed: int = 42,
    allow_download: bool = True,
    *,
    granularity: Granularity = "turn_window",
    max_chars: int = DEFAULT_MAX_CHARS,
) -> tuple[LongMemEvalTask, ...]:
    """Draw seeded samples in rounds, redistributing slots if a category runs out."""
    types = tuple(dict.fromkeys(question_types))
    if not types or limit < 1:
        raise ValueError("Provide at least one question type and a positive limit.")
    path = ensure_longmemeval_cached(cache_dir, split, allow_download)
    with path.open(encoding="utf-8") as source:
        rows = json.load(source)
    groups = defaultdict(list)
    for row in rows:
        groups[row["question_type"]].append(row)
    if unknown := set(types).difference(groups):
        raise ValueError(f"Unknown LongMemEval question types: {', '.join(sorted(unknown))}.")

    rng = random.Random(seed)
    for kind in types:
        rng.shuffle(groups[kind])
    sample = []
    while len(sample) < limit:
        if not any(groups[kind] for kind in types):
            break
        for kind in types:
            if groups[kind]:
                sample.append(groups[kind].pop())
                if len(sample) == limit:
                    break
    return tuple(_convert_task(raw, granularity=granularity, max_chars=max_chars) for raw in sample)
