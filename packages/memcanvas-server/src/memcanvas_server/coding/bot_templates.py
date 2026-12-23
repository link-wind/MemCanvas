"""Local role presets, validated persona fields and session ownership."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

from .auto_memory import unsafe
from .skills import discover_skills

TemplateKey = Literal["coordinator", "investigator", "reviewer", "architect", "custom"]


def clean(value: str) -> str:
    if unsafe(value) or "\x00" in value:
        raise ValueError("Unsafe bot content")
    return value.strip()


SafeText = Annotated[str, AfterValidator(clean)]
Boundary = Annotated[SafeText, Field(min_length=1, max_length=240, pattern=r"\S")]
SkillName = Annotated[str, Field(pattern=r"^[\w.-][\w.:-]{0,127}$"), AfterValidator(clean)]


class BotPersona(BaseModel, extra="forbid"):
    template_key: TemplateKey | None = None
    role: SafeText = Field("", max_length=400)
    soul_markdown: SafeText = Field("", max_length=4000)
    safety_boundaries: list[Boundary] = Field(default_factory=list, max_length=12)
    default_skills: list[SkillName] = Field(default_factory=list, max_length=8)


class BotTemplate(BaseModel):
    template_key: TemplateKey
    label_zh: str
    label_en: str
    role: str
    soul_markdown: str
    safety_boundaries: list[str]
    recommended_permission: Literal["read-only", "ask"] = "ask"


TEMPLATES = [
    BotTemplate(
        template_key="coordinator",
        label_zh="协调者",
        label_en="Coordinator",
        role="梳理目标，协调分工并核对交付结果。",
        soul_markdown=(
            "### 职责\n明确验收条件和模块依赖，拆分可并行的工作。"
            "\n### 交付\n汇总验证证据与待决问题。"
        ),
        safety_boundaries=["分工前确认文件范围。", "涉及数据删除或对外发布时先征得同意。"],
    ),
    BotTemplate(
        template_key="investigator",
        label_zh="缺陷排查",
        label_en="Investigator",
        role="复现缺陷，定位根因并验证最小修复。",
        soul_markdown=(
            "### 排查\n先阅读日志和相关代码，建立可复现步骤。"
            "\n### 验证\n用回归测试证明修复，记录剩余风险。"
        ),
        safety_boundaries=["先只读排查，确认根因后再修改。", "不要在生产数据上复现故障。"],
    ),
    BotTemplate(
        template_key="reviewer",
        label_zh="代码审查",
        label_en="Reviewer",
        role="只读审查代码变更、架构约束与回归风险。",
        soul_markdown=(
            "### 审查\n对照项目约束和代码漂移检查差异与测试。"
            "\n### 输出\n按严重度列出位置、影响和修复建议。"
        ),
        safety_boundaries=["保持只读，不修改文件或提交变更。", "区分静态发现与实测结果。"],
        recommended_permission="read-only",
    ),
    BotTemplate(
        template_key="architect",
        label_zh="重构测试",
        label_en="Refactor & test",
        role="收敛模块职责，补齐测试并保持外部行为稳定。",
        soul_markdown=(
            "### 重构\n梳理模块边界，先用测试固定现有行为。"
            "\n### 验证\n小步调整，逐步运行相关测试与架构检查。"
        ),
        safety_boundaries=["保留公共接口和用户数据。", "不要放宽测试或架构检查。"],
    ),
]
_BY_KEY = {t.template_key: t for t in TEMPLATES}


def save_persona(conn, bot_id, req):
    fields = req.model_dump(
        include={*BotPersona.model_fields, "look_around_focus", "look_around_enabled"},
        exclude_unset=True,
    )
    if req.action == "create" and (template := _BY_KEY.get(req.template_key)):
        for key in ("role", "soul_markdown", "safety_boundaries"):
            fields.setdefault(key, getattr(template, key))
    for key in ("safety_boundaries", "default_skills"):
        if key in fields:
            fields[key + "_json"] = json.dumps(fields.pop(key), ensure_ascii=False)
    if fields:
        assignments = ", ".join(f"{key}=?" for key in fields)
        conn.execute(
            f"UPDATE workbench_bots SET {assignments} WHERE id=?", (*fields.values(), bot_id)
        )


def project_bot(row):
    bot = dict(row)
    for key in ("safety_boundaries", "default_skills"):
        if key + "_json" in bot:
            bot[key] = json.loads(bot.pop(key + "_json"))
    bot["look_around_enabled"] = bool(bot.get("look_around_enabled"))
    if bot.get("coordinator") and not bot.get("template_key"):
        bot["template_key"] = "coordinator"
    return bot


def compile_bot_persona(bot_row, repo_root: Path | None) -> str:
    if not bot_row:
        return ""
    try:
        bot = project_bot(bot_row)
        persona = BotPersona.model_validate(
            {k: bot[k] for k in BotPersona.model_fields if k in bot}
        )
    except (ValueError, TypeError):
        return ""
    template = _BY_KEY.get(persona.template_key)
    soul = persona.soul_markdown or (template.soul_markdown if template else "")
    boundaries = persona.safety_boundaries
    if template and not persona.soul_markdown and not boundaries:
        boundaries = template.safety_boundaries
    sections = []
    if persona.role:
        sections.append(f"Role: {persona.role}")
    if soul:
        sections.append(f"SOUL\n{soul}")
    if boundaries:
        sections.append("Safety boundaries:\n" + "\n".join(f"- {line}" for line in boundaries))
    if persona.default_skills:
        available = {s["name"] for s in discover_skills(repo_root)}
        skills = [f"${s}" for s in dict.fromkeys(persona.default_skills) if s in available]
        if skills:
            sections.append("Default skills: " + ", ".join(skills))
    if persona.template_key == "coordinator":
        sections.append(
            "When recommending a new specialist, offer one JSON object in a "
            "memcanvas-bot-offer fenced block with name and template_key "
            "(investigator, reviewer or architect). Leave creation to the user."
        )
    if not sections:
        return ""
    return "## Active Bot Role & Safety Boundaries\n\n" + "\n\n".join(sections)


def session_persona(ws, canvas_id, session_id, root):
    if not session_id:
        return ""
    row = ws.coordination.one(
        """
        SELECT b.* FROM workbench_bots b WHERE b.canvas_id=? AND (
            b.home_session_id=? OR b.id IN (
                SELECT bot_id FROM workbench_tasks WHERE kind='session' AND source_id=?
                UNION SELECT t.bot_id FROM plan_item_attempts a
                JOIN orchestration_plans p ON p.id=a.plan_id
                JOIN coordination_tasks t ON t.id=p.task_id WHERE a.session_id=? AND t.canvas_id=?
                UNION SELECT w.bot_id FROM plan_node_runs n JOIN workbench_tasks w
                    ON w.kind='plan' AND w.source_id=n.plan_id WHERE n.session_id=?
            )
        ) ORDER BY (b.home_session_id=?) DESC LIMIT 1""",
        canvas_id,
        session_id,
        session_id,
        session_id,
        canvas_id,
        session_id,
        session_id,
    )
    return compile_bot_persona(row, root)
