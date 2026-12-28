"""Thinking effort: Off · Low · Medium · High.

Every model gets the same *cap* on thinking tokens for a given effort (so "High" means the same amount of room for
everyone), and, where the server tells us the model has its own effort levels, the closest native level too.

Unsloth Studio reports per loaded model how its reasoning is controlled (`reasoning_style`):
  enable_thinking         on/off only                     -> Off = off; Low/Medium/High = on, differing only by cap
  reasoning_effort        native levels, no off (gpt-oss)  -> Off is impossible: runs at its lowest level
  enable_thinking_effort  off switch + levels (Qwen4)      -> Off = off; Low/Medium/High = lowest/middle/top level
and `reasoning_always_on` for templates that always think.
"""
from __future__ import annotations

EFFORTS = ["off", "low", "medium", "high"]
LABELS = {"off": "Off", "low": "Low", "medium": "Medium", "high": "High", "on": "On (old runs)", "default": "Model default"}
DEFAULT_BUDGETS = {"low": 2048, "medium": 6144, "high": 16384}
BUDGETS = dict(DEFAULT_BUDGETS)


def apply_config(cfg: dict | None) -> None:
    BUDGETS.clear()
    BUDGETS.update(DEFAULT_BUDGETS)
    for k, v in (cfg or {}).items():
        if k in BUDGETS:
            BUDGETS[k] = max(256, int(v))


def budget_for(effort: str, legacy_budget: int = 8192) -> int:
    """Thinking tokens allowed per question on top of the answer itself."""
    if effort in BUDGETS:
        return BUDGETS[effort]
    if effort in ("on", "default"):  # runs from before effort levels
        return legacy_budget
    return 0


def off_room() -> int:
    """Room given at Off anyway, so a model that thinks regardless isn't cut off before it answers."""
    return BUDGETS["low"]


def caps_from_options(options) -> dict:
    """How a model's thinking is controlled, from the settings a server lists for it: LM Studio's ["off", "on"], or
    Ollama's [false, true] or ["low", "medium", "high"]. Nothing listed: unknown."""
    if not isinstance(options, list) or not options:
        return {}
    off = any(o in (False, "off", "none") for o in options)
    levels = [o for o in options if isinstance(o, str) and o not in ("off", "none", "on")]
    if off and len(options) == 1:
        return {"supports_reasoning": False}
    return {"supports_reasoning": True, "reasoning_effort_levels": levels, "reasoning_always_on": not off and not levels,
            "reasoning_style": "enable_thinking" if not levels else "enable_thinking_effort" if off else "reasoning_effort"}


def native_request(effort: str, caps: dict | None) -> tuple[dict | None, str]:
    """What to send for this effort, given what the server says the model supports.

    Returns (request fields, note). None means "unknown model controls": the backend falls back to a plain
    on/off switch.
    """
    if not caps:
        return None, ""
    if not caps.get("supports_reasoning"):
        return {}, "no thinking mode: every effort runs the same"
    style = caps.get("reasoning_style") or "enable_thinking"
    levels = list(caps.get("reasoning_effort_levels") or [])
    has_none = "none" in levels
    levels = [x for x in levels if x != "none"]  # "none" is an off switch, not an effort level
    if style == "reasoning_effort" and not levels:
        levels = ["low", "medium", "high"]
    always = bool(caps.get("reasoning_always_on"))

    if effort == "off":
        if always:
            return {}, "always thinks: its template can't switch thinking off"
        if style == "reasoning_effort":
            if has_none:
                return {"reasoning_effort": "none"}, ""
            return {"reasoning_effort": levels[0]}, f"can't switch thinking off: ran at its lowest level ({levels[0]})"
        return {"enable_thinking": False}, ""

    req: dict = {}
    if style in ("enable_thinking", "enable_thinking_effort"):
        req["enable_thinking"] = True
    level = None
    if levels and style in ("reasoning_effort", "enable_thinking_effort"):
        level = {"low": levels[0], "medium": levels[(len(levels) - 1) // 2], "high": levels[-1]}.get(effort)
        if level:
            req["reasoning_effort"] = level
    note = f"native level '{level}'" if level else "on/off model: effort set only by the thinking cap"
    return req, note
