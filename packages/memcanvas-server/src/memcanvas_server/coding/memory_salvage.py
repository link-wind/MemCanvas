"""Local owner decisions. Scanning (including Look Around) is read-only."""

import re
from datetime import UTC, datetime
from hashlib import sha256

from fastapi import HTTPException
from memcanvas.domain.models import utc_now
from memcanvas.engine.composition import extract_terms

from .auto_memory import memory_metadata, normalized, save_node, unsafe
from .ride_along import enqueue_ride_along

SALVAGE_LIMIT = 20
_ZH = re.compile(r"我(?:们)?(?:已|最终)?决定|确定采用|拍板|必须|禁止|统一使用|以后都|规则\s*[:：]")
_VERB = (
    r"\b(?:decide[ds]?|approve[ds]?|pick(?:ed|s)?|chose|"
    r"choose[sn]?|prefer(?:red|s)?|agreed|ruled)\b"
)
_REVERSE = re.compile(
    r"\b(?:reverted|dropped|no longer|instead|cancelled|canceled|superseded)\b|"
    r"改用|废弃|取消|不再|替代",
    re.I,
)
_REF = re.compile(
    r"(?<![\w./-])[\w./-]+\.[a-z0-9]+|#[0-9]+|\b[a-z]+[-_]\d+\b|\btask\s*#?\d+\b", re.I | re.ASCII
)


def is_owner_decision(text, owner_names=()):
    if "?" in text or "？" in text or unsafe(text):
        return False
    names = "|".join(re.escape(n) for n in ("owner", *owner_names) if n)
    person = rf"\b(?:{names})\b"
    return bool(
        _ZH.search(text)
        or re.search(
            rf"{person}.{{0,20}}?{_VERB}|\b(?:approved|decided|picked)\s+by\s+(?:the\s+)?{person}"
            rf"|\bper\s+(?:the\s+)?{person}|{person}['’]s\s+(?:decision|rule|call)\b"
            rf"|{person}\s+rule\s*[:：]",
            text,
            re.I,
        )
    )


def jaccard(left, right):
    return len(left & right) / max(1, len(left | right))


def _sentences(text):
    for line in re.sub(r"```.*?(?:```|\Z)", "\n", text, flags=re.S).splitlines():
        if unsafe(line) or line.lstrip().startswith(">"):
            continue
        for sentence in re.split(r"(?<=[。；;！!？?])|(?<=\.)\s+", line):
            if sentence.strip():
                yield sentence.strip()


def _references(text):
    return {match.casefold().split("/")[-1] for match in _REF.findall(text)}


def _timestamp(value):
    try:
        return datetime.fromisoformat(value).astimezone(UTC).isoformat()
    except ValueError:
        # Legacy imports without a real date cannot establish chronological precedence.
        return None


def _sources(ws, cid, names, forgotten_ids):
    active, sources = [], []
    for n in ws.store.list_working_nodes(cid):
        if n.kind == "capsule" or n.id in forgotten_ids or unsafe(n.title) or unsafe(n.content):
            continue
        text = n.content or n.title
        if n.status == "active":
            active.append(
                (n.updated_at.astimezone(UTC).isoformat(), text, set(extract_terms(text)))
            )
        elif n.status == "archived" and is_owner_decision(n.title + " " + n.content, names):
            sources.append((n.created_at.astimezone(UTC).isoformat(), "memory", n.id, text))

    for row in ws.store._conn.execute(
        """SELECT id,created_at,prompt FROM agent_runs
        WHERE canvas_id=? AND status='completed' AND actor_id='human'
        AND follow_up_of_attempt_id IS NULL
        AND json_extract(artifacts_json,'$.coordination_attempt_id') IS NULL
        ORDER BY created_at DESC,id""",
        (cid,),
    ):
        if stamp := _timestamp(row["created_at"]):
            for text in _sentences(row["prompt"]):
                if is_owner_decision(text, names):
                    sources.append((stamp, "run", row["id"], text))
    sources.sort(key=lambda entry: (entry[0], entry[1] == "memory"), reverse=True)
    return active, sources


def _newer_entries(db, cid, active, earliest):
    # Load answers only when at least one visible candidate needs a cross-check.
    for ts, text, words in active:
        if ts > earliest:
            yield ts, text, words
    for row in db.execute(
        """SELECT created_at,final_answer,
            CASE WHEN follow_up_of_attempt_id IS NULL
            AND json_extract(artifacts_json,'$.coordination_attempt_id') IS NULL
            THEN prompt ELSE '' END AS prompt
        FROM agent_runs WHERE canvas_id=? AND status='completed'
        AND julianday(created_at)>=julianday(?) ORDER BY created_at DESC,id""",
        (cid, earliest),
    ):
        stamp = _timestamp(row["created_at"])
        if stamp and stamp > earliest:
            for field in ("prompt", "final_answer"):
                for text in _sentences(row[field]):
                    yield stamp, text, set(extract_terms(text))


def scan_salvage_candidates(ws, cid, owner_names=()):
    db = ws.store._conn
    forgotten = db.execute(
        "SELECT node_id,content,normalized_text FROM forgotten_memories WHERE canvas_id=?", (cid,)
    ).fetchall()
    inactive = {
        r[0]
        for r in db.execute(
            "SELECT candidate_hash FROM memory_salvage_state "
            "WHERE canvas_id=? AND status!='offered'",
            (cid,),
        )
    }
    blocked = {r["normalized_text"] for r in forgotten if r["normalized_text"]}
    forgotten_terms = [set(extract_terms(r["content"])) for r in forgotten]
    active, sources = _sources(ws, cid, owner_names, {r["node_id"] for r in forgotten})

    def excluded(text, terms):
        key = normalized(text)
        return (
            not key
            or any(k in key or key in k for k in blocked)
            or any(jaccard(terms, old) >= 0.60 for old in forgotten_terms)
        )

    results, seen, queries = [], set(), []
    for stamp, source, sid, text in sources:
        day = stamp[:10]
        key = normalized(text)
        digest = sha256(f"{day}\n{key}".encode()).hexdigest()
        if digest in seen or digest in inactive or f"{cid}:{digest}" in inactive:
            continue
        seen.add(digest)
        terms, refs = set(extract_terms(text)), _references(text)
        if excluded(text, terms):
            continue
        if any(
            normalized(other) == key
            or (
                source == "run"
                and jaccard(terms, words) >= 0.60
                and not (ts > stamp and _REVERSE.search(other))
            )
            for ts, other, words in active
        ):
            continue
        queries.append((stamp, terms, refs))
        results.append(
            dict(
                candidate_hash=digest,
                day=day,
                source=source,
                source_id=sid,
                content=text,
                preview=text[:240],
                superseded_note=None,
            )
        )
        if len(results) == SALVAGE_LIMIT:
            break
    if queries:
        for ts, other, words in _newer_entries(db, cid, active, queries[-1][0]):
            if excluded(other, words):
                continue
            links = _references(other) if _REVERSE.search(other) else set()
            for i, (stamp, terms, refs) in enumerate(queries):
                if ts > stamp and (refs & links or jaccard(terms, words) >= 0.50):
                    results[i]["superseded_note"] = other[:160]
                    # Only a newer match may replace this note.
                    queries[i] = ts, terms, refs
    return results


def _resolve(ws, cid, candidate_hash, status, names):
    db = ws.store._conn
    candidate = next(
        (
            c
            for c in scan_salvage_candidates(ws, cid, names)
            if c["candidate_hash"] == candidate_hash
        ),
        None,
    )
    if not candidate:
        raise HTTPException(404, "Decision no longer available")
    # Equal day/text can occur independently on two canvases in the same workspace.
    existing = db.execute(
        "SELECT canvas_id FROM memory_salvage_state WHERE candidate_hash=?", (candidate_hash,)
    ).fetchone()
    key = f"{cid}:{candidate_hash}" if existing and existing[0] != cid else candidate_hash
    db.execute(
        """INSERT INTO memory_salvage_state
        (candidate_hash,canvas_id,status,superseded_note,updated_at) VALUES (?,?,?,?,?)
        ON CONFLICT(candidate_hash) DO UPDATE SET status=excluded.status,
        updated_at=excluded.updated_at,superseded_note=excluded.superseded_note""",
        (key, cid, status, candidate["superseded_note"], utc_now().isoformat()),
    )
    return candidate


def restore_salvage_candidate(ws, cid, candidate_hash, owner_names=()):
    with ws.store.transaction() as db:
        candidate = _resolve(ws, cid, candidate_hash, "restored", owner_names)
        text = candidate["content"]
        if candidate["source"] == "memory":
            old = ws.store.get_working_node(cid, candidate["source_id"])
            meta = dict(old.metadata)
            for k in ("retired_reason", "merged_into"):
                meta.pop(k, None)
            node, rev = save_node(ws, "human", cid, old, status="active", metadata=meta)
        else:
            node, rev = save_node(
                ws,
                "human",
                cid,
                title=text[:80],
                content=text,
                metadata={**memory_metadata("decision"), "source_run_id": candidate["source_id"]},
            )
        enqueue_ride_along(db, cid, "memory_updated", text, payload={"node_id": node.id})
        return dict(restored_node_id=node.id, working_rev=rev)


def dismiss_salvage_candidate(ws, cid, candidate_hash, owner_names=()):
    with ws.store.transaction():
        _resolve(ws, cid, candidate_hash, "dismissed", owner_names)
        return dict(candidate_hash=candidate_hash, status="dismissed")
