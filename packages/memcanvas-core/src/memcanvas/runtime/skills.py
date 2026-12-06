"""Composable, non-binding Agent workflow skill playbooks.

Skills inject optional workflow guidance into an Agent run without ever locking a
workspace's node kinds, tools, or linter checks. Projects can mix or switch playbooks
freely as they evolve from research to engineering and back.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel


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
    raw = path.read_text(encoding="utf-8", errors="replace").strip()
    lines = raw.splitlines()
    name = path.stem.replace("-", " ").replace("_", " ").title()
    description = f"Workspace skill from skills/{path.name}"
    body = raw
    if lines and lines[0].startswith("# "):
        name = lines[0][2:].strip() or name
        if len(lines) > 1 and lines[1].strip() and not lines[1].startswith("#"):
            description = lines[1].strip()[:140]
    return SkillTemplate(
        id=f"ws:{path.stem}",
        name=name,
        description=description,
        prompt_guidance=body,
        source="workspace",
    )


def list_skills(workspace_dir: str | Path | None = None) -> list[SkillTemplate]:
    """Return built-in playbooks plus any user-defined `skills/*.md` files in workspace_dir."""
    items = list(_BUILTIN_SKILLS)
    if workspace_dir is not None:
        skills_dir = Path(workspace_dir) / "skills"
        if skills_dir.is_dir():
            for md in sorted(skills_dir.glob("*.md")):
                if md.is_file():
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
