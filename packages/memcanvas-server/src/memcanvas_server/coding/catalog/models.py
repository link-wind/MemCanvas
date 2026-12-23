"""Public catalog contract and normalization of CLI/ACP listings."""

import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field, computed_field, field_validator

from ..antigravity_models import LEVELS, variant
from ..driver import CodingAgentId
from ..events import _object

MAX_MODELS = 512
_ORDER = {
    level: i
    for i, level in enumerate(
        ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")
    )
}
_ORDER["off"] = _ORDER["none"]


class EffortOption(BaseModel):
    value: str
    description: str | None = None


class AgentModelOption(BaseModel):
    id: str
    label: str
    description: str | None = None
    is_default: bool
    detail: str | None = None
    is_legacy: bool = False
    resolved_model: str | None = None
    effort_options: list[EffortOption] = []
    default_effort: str | None

    @field_validator("effort_options")
    @classmethod
    def order_levels(cls, levels):
        distinct = {}
        for level in levels:
            if level.value and level.value != "default":
                distinct.setdefault(level.value, level)
        known = iter(
            sorted(
                (v for v in distinct.values() if v.value in _ORDER), key=lambda v: _ORDER[v.value]
            )
        )
        return [next(known) if k in _ORDER else v for k, v in distinct.items()]

    @computed_field
    @property
    def efforts(self) -> list[str]:
        return [option.value for option in self.effort_options]


class AgentModelCatalogEntry(BaseModel):
    agent_id: CodingAgentId
    provider_instance_id: str = Field(default_factory=lambda data: data.get("agent_id", ""))
    available: bool
    status: Literal["ready", "loading", "signed_out", "unavailable", "error"]
    source: Literal["live", "cached", "unavailable"]
    stale: bool = False
    catalog_epoch: int
    revision: int
    configured_model: str | None = None
    configured_effort: str | None = None
    models: list[AgentModelOption]
    supports_custom_model: bool
    updated_at: str | None
    error: str | None


def _legacy(models):
    # Fold superseded variants only up to the oldest still-current sibling.
    parsed, newest, majors = {}, {}, {}
    for item in models:
        match = re.fullmatch(r"([a-z]+)-(\d+(?:\.\d+)*)(?:-([a-z][a-z0-9-]*))?", item.id)
        if not match or len(item.id) > 256:
            continue
        prefix, number, family = match.groups()
        version = list(map(int, number.split(".")))
        while len(version) > 1 and not version[-1]:
            version.pop()
        key = (prefix, family)
        parsed[item.id] = (key, version)
        newest[key] = max(version, newest.get(key, []))
        majors[prefix] = max(version[0], majors.get(prefix, 0))
    oldest = {}
    for (prefix, family), version in parsed.values():
        if version == newest[prefix, family] and version[0] == majors[prefix]:
            oldest[prefix] = min(version, oldest.get(prefix, version))
    for item in models:
        if item.id in parsed and not item.is_default:
            key, version = parsed[item.id]
            prefix = key[0]
            item.is_legacy = version <= oldest[prefix] and (
                version < newest[key] or version[0] < majors[prefix]
            )


def _antigravity(models):
    groups = {}
    for key in models:
        if parts := variant(key):
            family, separator, level = parts
            if separator == ":" or family not in models:
                groups.setdefault((family, separator), {})[level] = key
    families = {}
    members = {}
    # Process gateway variants last so their advertised levels take precedence.
    for (family, _separator), variants in sorted(
        groups.items(), key=lambda pair: pair[0][1] == ":"
    ):
        if len(variants) < 2:
            continue
        members.update(dict.fromkeys(variants.values(), family))
        level, first = next(iter(variants.items()))
        base = models.get(family) or models[first]
        label = base.label
        if family not in models:
            suffix = "extra high|xhigh" if level == "xhigh" else level
            label = re.sub(rf"\s*(?:\((?:{suffix})\)|[-:\s](?:{suffix}))$", "", label, flags=re.I)
        levels = [v for v in LEVELS if v in variants]
        families[family] = base.model_copy(
            update={
                "id": family,
                "label": label.strip() or family,
                "effort_options": [EffortOption(value=v) for v in levels],
                "default_effort": "high"
                if "high" in levels
                else "medium"
                if "medium" in levels
                else levels[0],
                "is_default": base.is_default
                or any(models[k].is_default for k in variants.values()),
            }
        )
    result = {}
    for key, item in models.items():
        key = members.get(key, key)
        result[key] = families.get(key, item)
    return result


def _claude(models):
    def priority(item):
        return (not item.is_default, {"opus": 0, "sonnet": 1, "haiku": 2}.get(item.id, 3))

    default = models.pop("default", None)
    target = default and default.resolved_model
    if target and target != "default":
        selected = models.get(target) or min(
            (m for m in models.values() if m.resolved_model == target), key=priority, default=None
        )
        if not selected:
            selected = models[target] = default.model_copy(update={"id": target, "label": target})
        for item in models.values():
            item.is_default = item is selected
    seen = {}
    for item in sorted(models.values(), key=priority):
        item.label = re.sub(r"^Claude (?=[a-z]+ \d)", "", item.label, flags=re.I)
        if re.fullmatch("[a-zA-Z]+", item.label):
            family = item.label
            version = re.match(rf"^{family} (\d+\.\d+)\b", item.description or "", re.I)
            slug = re.match(
                rf"^claude-{family}-(\d+)-(\d{{1,2}})\b", item.resolved_model or "", re.I
            )
            if version:
                item.label += f" {version[1]}"
            elif slug:
                item.label += f" {slug[1]}.{slug[2]}"
        if item.resolved_model:
            winner = seen.setdefault((item.label, item.resolved_model), item)
            if winner is not item:
                if not winner.efforts and item.efforts:
                    winner.effort_options, winner.default_effort = (
                        item.effort_options,
                        item.default_effort,
                    )
                del models[item.id]
    labels = Counter(m.label for m in models.values())
    for item in models.values():
        if labels[item.label] > 1:
            item.detail = item.id
            if item.resolved_model and item.resolved_model != item.id:
                item.detail += f" → {item.resolved_model}"


def _string(*values):
    return next((v.strip() for v in values if isinstance(v, str) and v.strip()), None)


def _rows(value):
    if isinstance(value, list):
        for row in value:
            if isinstance(row, dict) and isinstance(row.get("options"), list):
                yield from _rows(row["options"])
            elif isinstance(row, (dict, str)):
                yield {"value": row} if isinstance(row, str) else row


def parse_models(frame: dict, agent: str | None = None) -> list[AgentModelOption]:
    rows = frame.get("supportedModels") or frame.get("models") or frame.get("data")
    current = frame.get("model")
    if isinstance(rows, dict):
        current = rows.get("currentModelId")
        rows = rows.get("availableModels")
    efforts, default = [], None
    options = frame.get("configOptions")
    for option in options if isinstance(options, list) else []:
        option = _object(option)
        category = option.get("category")
        if category in (None, "other"):
            category = option.get("id")
        if category == "model" and not rows:
            rows, current = option.get("options"), option.get("currentValue")
        elif category in ("thought_level", "reasoning_effort", "effort", "thinking_level"):
            efforts, default = option.get("options"), option.get("currentValue")
    models = {}
    for index, row in enumerate(_rows(rows)):
        if index >= MAX_MODELS:
            raise ValueError("too many models")
        # Codex may have a separate listing id and runnable model slug.
        key = _string(
            row.get("model") if agent == "codex" else None,
            row.get("modelId"),
            row.get("value"),
            row.get("id"),
            row.get("model"),
        )
        if not key or row.get("hidden") or row.get("disabled"):
            continue
        row_efforts = efforts if agent != "agy" or key == current else []
        levels = row.get("supportedReasoningEfforts", row.get("supportedEffortLevels", row_efforts))
        values = {}
        if row.get("supportsEffort") is not False:
            for item in _rows(levels):
                level = _string(item.get("reasoningEffort"), item.get("value"), item.get("id"))
                if level and level != "default":
                    values.setdefault(
                        level,
                        EffortOption(value=level, description=_string(item.get("description"))),
                    )
        selected = _string(
            row.get("defaultReasoningEffort"),
            row.get("defaultEffort"),
            row.get("defaultEffortLevel"),
            default if agent != "agy" or key == current else None,
        )
        models[key] = AgentModelOption(
            id=key,
            label=_string(row.get("displayName"), row.get("name"), row.get("label"), key),
            description=_string(row.get("description")),
            is_default=bool(row.get("isDefault") or key == (current or "default")),
            effort_options=list(values.values()),
            resolved_model=_string(row.get("resolvedModel"), row.get("resolved_model")),
            default_effort=selected if selected in values else None,
        )
    if agent == "agy":
        models = _antigravity(models)
    if agent == "claude":
        _claude(models)
    if agent == "codex":
        _legacy(models.values())
    return list(models.values())
