"""Read only scalar metadata from local skills. Never import or run skill code."""

import os
import re
from collections.abc import Iterator
from pathlib import Path

from memcanvas_server.contracts.skills import ComposerSkill, Scope

_LIMIT = 64 * 1024


def _roots(repo: Path | None) -> Iterator[tuple[Path, Scope]]:
    if repo:
        for folder in (".codex", ".claude", ".agents"):
            yield repo / folder / "skills", "project"
    override = os.getenv("MEMCANVAS_USER_SKILLS_DIRS")
    if override is not None:
        for path in override.split(os.pathsep):
            if path:
                yield Path(path).expanduser().absolute(), "user"
    else:
        for folder in (".codex", ".claude", ".gemini/config"):
            yield Path.home() / folder / "skills", "user"


def _metadata(path: Path, scope: Scope) -> ComposerSkill | None:
    if not path.is_file() or path.stat().st_size > _LIMIT:
        return None
    with path.open("rb") as stream:
        lines = stream.read(_LIMIT).decode("utf-8-sig").splitlines()
    if not lines or lines[0].strip() != "---" or "---" not in lines[1:]:
        return None
    # Only top-level scalar fields, including indented folded/literal descriptions.
    fields: dict[str, str] = {}
    lines = lines[1:lines.index("---", 1)]
    for i, line in enumerate(lines):
        key, sep, value = line.partition(":")
        if not sep or key not in ("name", "description"):
            continue
        value = value.strip()
        if value in (">", "|", ">-", "|-", ">+", "|+"):
            block = []
            for part in lines[i+1:]:
                if part and not part[0].isspace():
                    break
                block.append(part.strip())
            value = (" " if value.startswith(">") else "\n").join(block).strip()
        elif value.startswith(("!", "&", "*", "[", "{")):
            return None
        elif len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].rstrip()
        fields[key] = value
    name = fields.get("name", "")
    if not re.fullmatch(r"[\w.-][\w.:-]{0,127}", name):
        return None
    return ComposerSkill(name=name, description=fields.get("description", ""), scope=scope)


def discover_skills(repo: Path | None) -> list[ComposerSkill]:
    found: dict[str, ComposerSkill] = {}
    for root, scope in _roots(repo):
        try:
            # Reject redirected roots (including a symlinked .codex parent).
            if Path(os.path.realpath(root)) != root or not root.is_dir():
                continue
            folders = sorted(root.iterdir())
        except OSError:
            continue
        for folder in folders:
            try:
                path = folder / "SKILL.md"
                if any(Path(os.path.realpath(p)) != p for p in (folder, path)):
                    continue
                if folder.is_dir() and (skill := _metadata(path, scope)):
                    found.setdefault(skill["name"], skill)
            except (OSError, UnicodeError):
                continue
            if len(found) == 100:
                break
        if len(found) == 100:
            break
    return sorted(found.values(), key=lambda s: (s["scope"], s["name"].casefold(), s["name"]))
