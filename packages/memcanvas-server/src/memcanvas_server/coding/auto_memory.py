"""Deterministic turn-end memory. Only owner prose and the final answer enter extraction."""

import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from memcanvas.domain.models import Attachment
from memcanvas.engine.artifacts import compute_code_ref_fingerprint, load_workspace_repo_root
from memcanvas.engine.composition import extract_terms

_UNSAFE = re.compile(
    r"sk-|gh[pousr]_|github_pat_|AKIA|ASIA[A-Z0-9]{16}|Bearer\s|BEGIN [\w ]*PRIVATE KEY|"
    r"(?:api[_-]?key|token|password|passwd|secret|密码|密钥)['\"]?\s*[:=]|"
    r"ignore (?:all )?(?:previous|prior|above) instructions?|override (?:the )?system prompt|"
    r"disregard (?:the )?(?:above|previous)|忽略(?:之前|上面|先前|以上)(?:的|所有)*指令|"
    r"覆盖系统提示|(?:https?|postgres(?:ql)?|mysql)://[^/\s:]+:[^/\s]+@|"
    r"xox[baprs]-|AIza[\w-]{30,}|eyJ[\w-]+\.eyJ[\w-]+\.",
    re.I,
)
_LABELS = {
    "decision": "决策|decisions?",
    "constraint": "约束|注意事项|constraints?|caveats?",
    "convention": "约定|规范|原则|conventions?|rules?",
    "architecture": "架构|architecture",
}
_LABEL = re.compile(r"^(" + "|".join(_LABELS.values()) + r")\s*(?:[:：]\s*|$)", re.I)
_CUES = {
    "constraint": r"禁止|不要再|必须|不得|\b(?:must not|never use)\b",
    "decision": r"决定采用|改用.+替代|\b(?:decided to|replaced .+ with)\b",
    "convention": r"统一通过|\bstandardized on\b",
    "architecture": r"架构上",
}
_DIRECTIVE = re.compile(
    r"记住|以后都|统一使用|统一采用|规范|约定|原则|默认使用|"
    r"\b(?:remember that|always use)\b",
    re.I,
)
_ASK = re.compile(
    r"[?？]|^(?:是否|为什么|怎样|如何|能否|可以吗|(?:what|how|why|should we|can we)\b)|"
    r"有什么|有哪些|是什么|要不要|是不是|(?:吗|么)[。.!！]?$|"
    r"^(?:请)?(?:总结|列出|解释|梳理|介绍|查看|检查)(?:一下)?[^。]*?(?:规范|约定|原则)|"
    r"不(?:要|用|必)记住|(?:don't|do not) remember",
    re.I,
)
_CASUAL = re.compile(
    r"(?:你?好[的呀啊]?|嗨|谢谢你?|多谢|收到|明白了?|行|嗯+|hi|hello|thanks?|thank you|"
    r"ok(?:ay)?|got it|sure)[\s!！。.,，~～]*",
    re.I,
)


def unsafe(text):
    return bool(_UNSAFE.search(" ".join(unicodedata.normalize("NFKC", text).split())))


def _candidates(text, owner=False):
    section = None
    # Reject the entire physical line before splitting it into sentences. In
    # particular, an unsafe suffix must not disappear at the 280-character cap.
    prose = re.sub(r"```.*?(?:```|\Z)", "\n", text, flags=re.S)
    prose = re.sub(
        r"-----BEGIN [^\n]*PRIVATE KEY-----.*?(?:END [^\n]*PRIVATE KEY-----|\Z)",
        "",
        prose,
        flags=re.S | re.I,
    )
    separated = False
    for raw in prose.splitlines():
        raw = raw.strip()
        if not raw:
            separated = True
            continue
        bullet = re.match(r"^(?:[-*+]\s+|\d+[.)、]\s*)", raw)
        if raw.startswith((">", "#")) or (separated and not bullet):
            section = None
        separated = False
        line = re.sub(r"^(?:#{1,6}\s*|[-*+]\s+|\d+[.)、]\s*)", "", raw)
        line = line.replace("**", "").replace("`", "").strip()
        if not line or raw.startswith(">") or unsafe(raw) or unsafe(line):
            continue
        if owner and re.fullmatch(r"(?:请)?(?:记住|remember that)[:：]?", line, re.I):
            section = "decision"
            continue
        match = _LABEL.match(line)
        if match:
            label = next(k for k, pat in _LABELS.items() if re.fullmatch(pat, match[1], re.I))
            line = line[match.end() :].strip()
            if not line:
                section = label
                continue
        else:
            label = section
            if raw.startswith("#") or line.endswith((":", "：")):
                section = None
                continue
        for sentence in re.split(r"(?<=[。；;！!？?])|(?<=\.)\s+", line):
            sentence = sentence.strip()
            if _ASK.search(sentence) or _CASUAL.fullmatch(sentence):
                continue
            if re.search(
                r"^(?:建议|可以考虑|可能|如果|maybe|consider |we could |if )", sentence, re.I
            ):
                continue
            if owner and not (
                label
                or _DIRECTIVE.search(sentence)
                or re.search(_CUES["constraint"], sentence, re.I)
            ):
                continue
            category = label or next(
                (k for k, cue in _CUES.items() if re.search(cue, sentence, re.I)), None
            )
            if owner and not category and _DIRECTIVE.search(sentence):
                category = (
                    "convention"
                    if re.search(r"以后都|统一|规范|约定|原则|默认|always use", sentence, re.I)
                    else "decision"
                )
            if not category:
                continue
            content = re.sub(
                r"^(?:请)?(?:记住|remember that\b)\s*[:：,，]?\s*", "", sentence, flags=re.I
            ).strip()[:280]
            if len(content) >= 3 and extract_terms(content) and not unsafe(content):
                yield category, content
            label = section


def normalized(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def _similarity(content, terms, other):
    if normalized(content) == normalized(other):
        return 1.0
    old = set(extract_terms(other))
    return len(terms & old) / max(1, len(terms | old))


def clear_matching(db, cid, content, *, owner_terms=None):
    """Return False for a blocked automatic write. Manual adds are explicit by definition."""
    terms = set(extract_terms(content))
    matches = [
        row["id"]
        for row in db.execute(
            "SELECT id,normalized_text,content FROM forgotten_memories WHERE canvas_id=?", (cid,)
        )
        if row["normalized_text"] == normalized(content)
        or _similarity(content, terms, row["content"]) >= 0.72
    ]
    if (
        matches
        and owner_terms is not None
        and (not terms or len(terms & owner_terms) / len(terms) < 0.50)
    ):
        return False
    db.executemany("DELETE FROM forgotten_memories WHERE id=?", [(i,) for i in matches])
    return True


def _attachments(root, files, content, existing):
    refs = list(existing)
    paths = list(dict.fromkeys(str(f) for f in files))
    names = Counter(Path(uri).name for uri in paths)
    for uri in paths:
        path = Path(uri)
        pattern = re.escape(uri)
        if path.suffix and names[path.name] == 1:
            pattern = f"(?:{pattern}|{re.escape(path.name)})"
        if (
            not uri
            or path.is_absolute()
            or ".." in path.parts
            or "#" in uri
            or unsafe(uri)
            or not re.search(
                r"(?<![\w./-])(?:\./)?" + pattern + r"(?![\w/-]|\.\w)", content, re.ASCII
            )
        ):
            continue
        try:
            digest, _, _ = compute_code_ref_fingerprint(uri, base_dir=root, allowed_roots=[root])
        except (OSError, ValueError):
            continue
        for i, ref in enumerate(refs):
            if ref.type == "code_ref" and ref.uri == uri and not (ref.line_start or ref.line_end):
                refs[i] = ref.model_copy(update={"sha256": digest, "excerpt": ""})
                break
        else:
            refs.append(Attachment(type="code_ref", title=path.name, uri=uri, sha256=digest))
    return refs


def save_node(ws, actor, cid, old=None, **changes):
    fields = dict(kind="decision")
    if old:
        fields = old.model_dump(exclude={"id", "canvas_id", "created_at", "updated_at"})
        fields["node_id"] = old.id
    return ws.canvas.upsert_node(
        actor, cid, expected_rev=ws.store.get_canvas(cid).working_rev, **(fields | changes)
    )


def memory_metadata(category, old=None, run_id=None):
    meta = dict(old.metadata) if old else {}
    for key in ("constraint", "auto_captured", "inferred"):
        meta.pop(key, None)
    meta.update(memory_category=category, provenance="human_decision")
    if category == "constraint":
        meta["constraint"] = True
    if run_id:
        meta.update(auto_captured=True, provenance="auto_captured", source_run_id=run_id)
    return meta


def capture_turn_memory(
    ws, ws_dir, *, canvas_id, actor_id, run_id, prompt, final_answer, changed_files=()
) -> list[dict[str, Any]]:
    if not (final_answer or "").strip() or not ws.scope.has_role(actor_id, canvas_id, "write"):
        return []
    if _CASUAL.fullmatch(prompt.strip()):
        return []
    directives = list(_candidates(prompt, owner=True))
    candidates = directives + list(_candidates(final_answer))
    if not candidates:
        return []
    owner_terms = {t for _, text in directives for t in extract_terms(text)}
    root = load_workspace_repo_root(Path(ws_dir)) or Path(ws_dir)
    receipts = {}
    files = tuple(changed_files or ())
    with ws.store.transaction() as db:
        nodes = {
            n.id: n
            for n in ws.store.list_working_nodes(canvas_id)
            if n.status == "active" and n.kind != "capsule"
        }
        for category, content in candidates:
            if not clear_matching(db, canvas_id, content, owner_terms=owner_terms):
                continue
            terms = set(extract_terms(content))
            score, old = max(
                ((_similarity(content, terms, n.content or n.title), n) for n in nodes.values()),
                key=lambda pair: pair[0],
                default=(0, None),
            )
            if score >= 0.85 or (score >= 0.50 and old.id in receipts):
                continue
            if score < 0.50:
                old = None
            node, _ = save_node(
                ws,
                actor_id,
                canvas_id,
                old,
                title=content[:80],
                content=content,
                metadata=memory_metadata(category, old, run_id),
                attachments=_attachments(root, files, content, old.attachments if old else []),
            )
            nodes[node.id] = node
            receipts[node.id] = dict(
                node_id=node.id,
                action="updated" if old else "added",
                kind=node.kind,
                category=category,
                title=node.title,
                content=node.content,
                forgotten=False,
            )
            if len(receipts) == 3:
                break
    return list(receipts.values())
