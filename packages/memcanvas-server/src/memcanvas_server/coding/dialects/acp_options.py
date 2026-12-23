"""Resolve requested session options only against ACP-advertised choices."""

from ..antigravity_models import variant
from ..events import _object

EFFORT_KEYS = ("thought_level", "effort", "reasoning_effort", "thinking_level")
_MODE_IDS = {"read-only": "plan", "ask": "default", "auto": "auto"}
_AGY_HOST_RULE = (
    "MemCanvas host permission rule: "
    "When a turn instructs read-only / Plan analysis ('Analyze only'), "
    "the host disables shell and write approvals and denying a permission aborts the turn; "
    "during read-only turns NEVER call run_command, write_file, or edit_file — "
    "use read-only file inspection, search, or direct analysis instead. "
    "When a turn permits workspace edits ('Apply changes'), use tools normally."
)


def antigravity_host_meta(init_result):
    caps = _object(_object(init_result).get("agentCapabilities"))
    agy = _object(_object(caps.get("_meta")).get("antigravity"))
    if _object(agy.get("systemPrompt")).get("append") is True:
        return {"antigravity": {"systemPrompt": {"append": _AGY_HOST_RULE}}}
    return None


def mode_change(result, permission_mode):
    target = _MODE_IDS.get(permission_mode)
    modes = _object(result.get("modes"))
    raw = modes.get("availableModes")
    available = [
        item if isinstance(item, str) else item.get("id") or item.get("modeId")
        for item in (raw if isinstance(raw, list) else [])
        if isinstance(item, (str, dict))
    ]
    if target and target in available and target != modes.get("currentModeId"):
        return "session/set_mode", {"modeId": target}
    return None


def _option(options, keys):
    for item in options if isinstance(options, list) else []:
        option = _object(item)
        if isinstance(option.get("id"), str) and (
            option["id"] in keys or option.get("category") in keys
        ):
            return option
    return {}


def _choices(items):
    for item in items if isinstance(items, list) else []:
        if isinstance(item, str):
            yield item
            continue
        item = _object(item)
        if item.get("disabled") or item.get("hidden"):
            continue
        if "options" in item:
            yield from _choices(item["options"])
        elif isinstance(value := item.get("value") or item.get("modelId"), str):
            yield value


def _resolve(model, effort, current, choices):
    parsed = variant(model)
    if parsed and model in choices and (not effort or parsed[2] == effort):
        return model
    family = parsed[0] if parsed else model
    level = effort or (parsed and parsed[2])
    variants = [v for v in choices if (parts := variant(v)) and parts[0] == family]
    # Gateways may list both a base and several concrete, leveled IDs.
    if level and f"{family}:{level}" in variants:
        return f"{family}:{level}"
    if not level and current in variants:
        return current
    if family in choices:
        return family
    if level and f"{family}-{level}" in variants:
        return f"{family}-{level}"
    if model in choices:
        return model
    return current if current in variants else next(iter(variants), None)


def model_change(result, model, effort):
    if not model:
        return None
    option = _option(result.get("configOptions"), ("model",))
    models = _object(result.get("models"))
    if option:
        current, choices = option.get("currentValue"), option.get("options")
    else:
        current, choices = models.get("currentModelId"), models.get("availableModels")
    value = _resolve(model, effort, current, list(_choices(choices)))
    if not value or value == current:
        return None
    if option:
        return "session/set_config_option", {"configId": option["id"], "value": value}
    return "session/set_model", {"modelId": value}


def effort_change(options, effort):
    option = _option(options, EFFORT_KEYS)
    if (
        effort
        and effort != option.get("currentValue")
        and effort in _choices(option.get("options"))
    ):
        return "session/set_config_option", {"configId": option["id"], "value": effort}
    return None
