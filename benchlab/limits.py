"""What counts as good: where each colour, bar and energy bolt begins. All of it can be changed in Settings."""
from __future__ import annotations

from itertools import pairwise

from .core import REGISTRY
from .profiles import BUILTIN

DEFAULTS = {
    "bars": [90, 80, 70, 60],           # Overall: 4 bars from 90, 3 from 80, ...
    "scores": [90, 80, 70],             # light green, dark green and amber from; red below
    "speed": [50, 40, 20],              # tokens per second: light green, dark green and amber from; red below
    "graph": {"score": 90, "speed": 50},        # Quality vs speed: good from this score, fast from this many tokens per second
    "time": {"light": [15, 30], "medium": [35, 80], "thorough": [90, 180], "extensive": [240, 540]},    # minutes, at Off
    "thinking": {"low": 3, "medium": 4, "high": 5},     # that many times longer, and more energy, than at Off
    "slow": 2,                          # amber up to this many times the most that is expected; red above
    "energy_as": "bolts",               # or "numbers"
    "bolt": {"light": 20, "medium": 60, "thorough": 140, "extensive": 400},     # Wh, at Off; five bolts are shown
    "energy": {"light": [25, 45], "medium": [75, 130], "thorough": [180, 300], "extensive": [500, 900]},     # Wh, at Off
}
CURRENT = dict(DEFAULTS)


def _number(v, low: float, high: float) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and low <= v <= high


def _steps(v, n: int, low: float, high: float, falling: bool) -> bool:
    return (isinstance(v, list) and len(v) == n and all(_number(x, low, high) for x in v)
            and all(a > b if falling else a < b for a, b in pairwise(v)))


def _table(v, like: dict, ok) -> bool:
    return isinstance(v, dict) and v.keys() == like.keys() and all(map(ok, v.values()))


# What each must be, and what to say if it isn't
RULES = {
    "bars": (lambda v: _steps(v, 4, 0, 100, True),
             "Overall bars need four numbers from 0 to 100, each lower than the one before."),
    "scores": (lambda v: _steps(v, 3, 0, 100, True), "Scores need three numbers from 0 to 100, each lower than the one before."),
    "speed": (lambda v: _steps(v, 3, 0, 1e6, True), "Speed needs three numbers, each lower than the one before."),
    "graph": (lambda v: _table(v, DEFAULTS["graph"], lambda x: _number(x, 1, 1e6)) and v["score"] <= 99,
              "Good needs a score from 1 to 99, and fast needs 1 token per second or more."),
    "time": (lambda v: _table(v, DEFAULTS["time"], lambda x: _steps(x, 2, 0, 1e6, False)),
             "Each expected time needs a shortest and a longest number of minutes."),
    "thinking": (lambda v: _table(v, DEFAULTS["thinking"], lambda x: _number(x, 1, 1000)),
                 "Thinking can't make a run shorter: use 1 or more for each level."),
    "slow": (lambda v: _number(v, 1, 1000), "Amber must go up to at least 1 times what's expected."),
    "energy_as": (lambda v: v in ("bolts", "numbers"), "Energy is shown as bolts or as numbers."),
    "bolt": (lambda v: _table(v, DEFAULTS["bolt"], lambda x: _number(x, 1e-6, 1e6)), "A bolt must stand for more than 0 Wh."),
    "energy": (lambda v: _table(v, DEFAULTS["energy"], lambda x: _steps(x, 2, 0, 1e6, False)),
               "Each expected energy needs a lowest and a highest number of Wh."),
}


def clean(custom: dict) -> dict:
    """Only what differs from the defaults. ValueError says what's wrong."""
    for k, v in custom.items():
        if k not in RULES:
            raise ValueError(f"There is no limit called {k!r}.")
        if not RULES[k][0](v):
            raise ValueError(RULES[k][1])
    return {k: v for k, v in custom.items() if v != DEFAULTS[k]}


def apply_config(custom: dict) -> None:
    """Values that make no sense (from editing the file by hand) are left at their defaults."""
    CURRENT.update(DEFAULTS)
    CURRENT.update({k: v for k, v in custom.items() if k in RULES and RULES[k][0](v)})


def usual_questions() -> dict[str, int]:
    """How many questions a full run of each built-in profile asks: what its expected time is about."""
    def asked(key, n):
        return min((x for x in (n, REGISTRY[key].max_items) if x is not None), default=0)
    return {p: sum(asked(k, n) for k, n in BUILTIN[p]["counts"].items() if k in REGISTRY) for p in DEFAULTS["time"]}
