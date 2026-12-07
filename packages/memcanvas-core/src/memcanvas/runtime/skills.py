"""Composable, non-binding Agent workflow skill playbooks.

Skills inject optional workflow guidance into an Agent run without ever locking a
workspace's node kinds, tools, or linter checks. Projects can mix or switch playbooks
freely as they evolve from research to engineering and back.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from memcanvas.atomic_files import atomic_write_text
from memcanvas.domain.errors import InvalidReferenceError, NotFoundError, PermissionDeniedError

_SKILL_SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


class SkillTemplate(BaseModel):
    """Optional workflow playbook injectable into an Agent session."""

    id: str
    name: str
    description: str
    prompt_guidance: str
    source: Literal["builtin", "workspace"] = "builtin"


_BUILTIN_SKILLS: tuple[SkillTemplate, ...] = (
    SkillTemplate(
        id="progressive-engineering",
        name="渐进式软件工程与架构构造",
        description="从顶层模块架构、开源项目参照、UI 原型图到关键代码挂载与变更影响面追踪。",
        prompt_guidance=(
            "## Active Playbook: Progressive Software Engineering\n"
            "1. Start from architecture: decompose the app/system into clear `module` nodes "
            "(progress='planned') linked by `depends_on`.\n"
            "2. Ground design in proven ecosystems: search and mount open-source `reference` "
            "nodes (`type='repo'` / `'url'`) linked via `references` noting what to reuse.\n"
            "3. Construct progressively with multimodal artifacts: attach UI mockups/HTML "
            "prototypes (`type='image'` / `'html'`) and key source files (`type='code_ref'` "
            "with line ranges & sha256) as `artifact` nodes linked via `implements`.\n"
            "4. Capture critical trade-offs as `decision` nodes and platform/performance "
            "redlines as `evidence` nodes linked via `qualifies`.\n"
            "5. Modularize large subsystems cleanly: use `create_canvas` to spin out a dedicated "
            "sub-canvas for detailed subsystem design, `mutate_graph` inside it, `pack_canvas` "
            "to freeze a versioned Capsule (`@v1`), and `import_capsule` back into the root "
            "architecture canvas. Run `lint_canvas` + `trace_impact` when requirements drift."
        ),
    ),
    SkillTemplate(
        id="research-experiment",
        name="科研攻关与实验复现",
        description=(
            "围绕方法模块、论文与开源 baseline、训练脚本、实验曲线图与消融局限展开渐进研究。"
        ),
        prompt_guidance=(
            "## Active Playbook: Research & Experimentation\n"
            "1. Structure hypotheses & method pillars as `module` nodes and key methodological "
            "choices as `decision` nodes.\n"
            "2. Mount papers (`search_arxiv` / `ingest_arxiv`) and open-source baselines "
            "(`search_github`) as `reference` nodes.\n"
            "3. Mount training/evaluation scripts (`code_ref`) and experiment figures/tables "
            "(`image` / `doc`) as `artifact` nodes with `depends_on` edges (e.g. figure -> script) "
            "so code drift immediately highlights stale plots.\n"
            "4. Record benchmark numbers, failure modes, and caveats as `evidence` nodes linked "
            "via `supports` / `qualifies` / `contradicts`, and always lint before packing."
        ),
    ),
    SkillTemplate(
        id="general-project",
        name="通用复杂项目与方案设计",
        description="适合产品规划、技术调研、内容创作或跨阶段混合项目的轻量结构化构造。",
        prompt_guidance=(
            "## Active Playbook: General Progressive Project\n"
            "1. Break the goal into clear `module` milestones with `progress` tracking "
            "(`planned` -> `building` -> `verified`).\n"
            "2. Attach concrete outputs (diagrams, prototypes, drafts, scripts) as `artifact` "
            "nodes and external benchmarks/docs as `reference` nodes.\n"
            "3. Record key choices as `decision` nodes and constraints/risks as `evidence` nodes, "
            "packing finished workstreams into reusable Capsules."
        ),
    ),
)


def _parse_workspace_skill_file(path: Path) -> SkillTemplate:
    text = path.read_bytes().decode("utf-8", errors="replace")
    raw = text.strip()
    lines = raw.splitlines()
    name = path.stem.replace("-", " ").replace("_", " ").title()
    description = f"Workspace skill from skills/{path.name}"
    body = raw
    if lines and lines[0].startswith("# "):
        name = lines[0][2:].strip() or name
        if len(lines) > 1 and lines[1].strip() and not lines[1].startswith("#"):
            description = lines[1].strip()[:140]
        header, _, remainder = text.partition("\n")
        saved_description, separator, guidance = remainder.partition("\n\n")
        if separator and "\n" not in saved_description and header.startswith("# "):
            description = saved_description
            body = guidance
    return SkillTemplate(
        id=f"ws:{path.stem}",
        name=name,
        description=description,
        prompt_guidance=body,
        source="workspace",
    )


def _workspace_skill_path(workspace_dir: Path, slug: str) -> Path:
    if not _SKILL_SLUG.fullmatch(slug):
        raise InvalidReferenceError("Invalid workspace skill slug.")
    skills_dir = workspace_dir / "skills"
    path = skills_dir / f"{slug}.md"
    if skills_dir.is_symlink() or path.is_symlink():
        raise PermissionDeniedError(message="Workspace skill paths cannot be symbolic links.")
    return path


def save_workspace_skill(
    workspace_dir: Path,
    *,
    slug: str | None = None,
    name: str,
    description: str = "",
    prompt_guidance: str,
) -> SkillTemplate:
    name = name.strip()
    if name.splitlines() != [name] or (description and description.splitlines() != [description]):
        raise InvalidReferenceError("Use a name and optional description on separate single lines.")
    if slug is None:
        ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
        slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:64].rstrip("-")
        if not slug:
            slug = f"skill-{hashlib.sha256(name.encode()).hexdigest()[:12]}"
    path = _workspace_skill_path(workspace_dir, slug)
    if any(skill.id == slug for skill in _BUILTIN_SKILLS):
        raise PermissionDeniedError(message="Built-in skills cannot be overwritten.")
    if path.exists() and not path.is_file():
        raise InvalidReferenceError("Workspace skill path must be a regular file.")
    atomic_write_text(path, f"# {name}\n{description}\n\n{prompt_guidance}")
    return _parse_workspace_skill_file(path)


def delete_workspace_skill(workspace_dir: Path, skill_id: str) -> None:
    if not skill_id.startswith("ws:"):
        raise PermissionDeniedError(message="Only workspace skills can be deleted.")
    path = _workspace_skill_path(workspace_dir, skill_id.removeprefix("ws:"))
    if not path.is_file():
        raise NotFoundError("Workspace skill not found.")
    path.unlink()


def list_skills(workspace_dir: str | Path | None = None) -> list[SkillTemplate]:
    """Return built-in playbooks plus any user-defined `skills/*.md` files in workspace_dir."""
    items = list(_BUILTIN_SKILLS)
    if workspace_dir is not None:
        skills_dir = Path(workspace_dir) / "skills"
        if skills_dir.is_dir() and not skills_dir.is_symlink():
            for md in sorted(skills_dir.glob("*.md")):
                if md.is_file() and not md.is_symlink():
                    items.append(_parse_workspace_skill_file(md))
    return items


def get_skill(skill_id: str, workspace_dir: str | Path | None = None) -> SkillTemplate | None:
    """Resolve an optional skill playbook by id."""
    target = skill_id.strip()
    if not target:
        return None
    for skill in list_skills(workspace_dir=workspace_dir):
        if skill.id == target:
            return skill
    return None
