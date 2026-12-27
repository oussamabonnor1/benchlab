"""Benchmark profiles: how many items of each benchmark to run, and how hard the generated ones get.

Each profile borrows a few questions from the level above it (harder benchmarks, longer documents, longer logic
chains), so even the smallest one has something to separate strong models from weak ones.

Rough wall-clock per model on an 8 GB GPU at ~60-120 tok/s with thinking Off:
  light ~15-30 min · medium ~35-80 min · thorough ~1.5-3 h · extensive ~4-9 h
Thinking effort multiplies that by roughly 2-10x. The internal keys never change, so stored runs keep working;
only the labels shown in the app do.
"""
from __future__ import annotations

import copy

from .core import REGISTRY

# key: (light, medium, thorough, extensive). None = use every item available.
COUNTS: dict[str, tuple] = {
    # --- procedurally generated (fresh every seed, cannot be memorised) ---
    "calendar":        (8, 20, 40, 100),
    "date_math":       (6, 15, 30, 80),
    "arithmetic":      (6, 15, 30, 80),
    "web_of_lies":     (5, 15, 30, 80),
    "zebra":           (3, 8, 20, 50),
    "text_ops":        (8, 20, 40, 100),
    "json_extract":    (5, 12, 30, 60),
    "ruler":           (6, 12, 24, 48),
    # --- hand-written ---
    "trivia":          (15, 40, 80, None),
    "code_tasks":      (5, 12, None, None),
    # --- public datasets (downloaded once, cached) ---
    "gsm8k":           (8, 25, 60, 250),
    "math500":         (4, 15, 40, 150),
    "mmlu_pro":        (14, 42, 112, 420),
    "arc":             (8, 20, 50, 150),
    "truthfulqa":      (6, 20, 50, 150),
    "bbh":             (6, 27, 81, 270),
    "humaneval":       (5, 15, 40, None),
    "mbpp":            (4, 15, 40, 150),
    "code_elixir":     (3, 8, 20, 60),
    "code_rust":       (3, 8, 20, 60),
    "code_go":         (3, 8, 20, 60),
    "code_js":         (3, 8, 20, 60),
    "gsm_plus":        (8, 24, 56, 160),
    "ifeval":          (8, 25, 60, 150),
    "faitheval":       (6, 20, 50, 150),
    "bfcl":            (7, 21, 56, 140),
    # --- pictures (only for models that can read them) ---
    "mmstar":          (6, 18, 48, 150),
    "countbench":      (4, 12, 30, 100),
    # --- three.js pages, opened in a real browser (slow: each answer is a whole page of code) ---
    "threejs":         (5, 10, None, None),
}

_ORDER = ["light", "medium", "thorough", "extensive"]

PROFILES = {
    "light": {
        "label": "Easy",
        "summary": "Quick check (~15-30 min/model). Small samples plus a few hard questions: spots a clearly weak "
                   "model, too small to separate two close ones.",
        "stretch": "Borrowed from the next level: competition math, BIG-Bench Hard and MBPP questions, an 8k-token "
                   "document, logic chains of up to 10 people.",
        "thinking_budget": 8192,
        "needle_sizes": [2000, 8000],
        "web_max": 10,
    },
    "medium": {
        "label": "Medium",
        "summary": "Everyday comparison (~35-80 min/model). Every benchmark, with enough questions to compare.",
        "stretch": "Borrowed from the next level: a 16k-token document and logic chains of up to 12 people.",
        "thinking_budget": 8192,
        "needle_sizes": [4000, 16000],
        "web_max": 12,
    },
    "thorough": {
        "label": "Hard",
        "summary": "Decision-grade (~1.5-3 h/model). Enough questions that ~10-point differences are meaningful.",
        "stretch": "Borrowed from the next level: a 24k-token document and logic chains of up to 14 people.",
        "thinking_budget": 16384,
        "needle_sizes": [4000, 8000, 16000, 24000],
        "web_max": 14,
    },
    "extensive": {
        "label": "Extreme",
        "summary": "Everything at full size (~4-9 h/model): large samples, full HumanEval+, documents up to 32k tokens.",
        "stretch": "The hardest settings: documents up to 32k tokens and logic chains of up to 16 people.",
        "thinking_budget": 16384,
        "needle_sizes": [4000, 8000, 16000, 32000],
        "web_max": 16,
    },
}

for i, name in enumerate(_ORDER):
    PROFILES[name]["counts"] = {k: v[i] for k, v in COUNTS.items()}
    PROFILES[name]["builtin"] = True
    PROFILES[name]["modified"] = False

BUILTIN = copy.deepcopy(PROFILES)


def apply_config(cfg: dict | None) -> None:
    """Rebuild PROFILES from the built-ins plus [profiles.*] tables in benchlab.toml.

    A table named like a built-in profile overrides it (and can be reset); any other name adds a profile.
    Counts: a number, 0 to skip, or "all".
    """
    PROFILES.clear()
    PROFILES.update(copy.deepcopy(BUILTIN))
    for key, v in (cfg or {}).items():
        base = PROFILES.get(key) or {**copy.deepcopy(BUILTIN["medium"]), "builtin": False, "label": key, "summary": ""}
        p = copy.deepcopy(base)
        for f in ("label", "summary", "thinking_budget", "needle_sizes", "web_max", "stretch"):
            if f in v:
                p[f] = v[f]
        for b, c in (v.get("counts") or {}).items():
            p["counts"][b] = None if c in ("all", -1, None) else int(c)
        p["modified"] = key in BUILTIN
        PROFILES[key] = p


def profile_to_config(p: dict) -> dict:
    return {"label": p["label"], "summary": p.get("summary", ""), "thinking_budget": int(p.get("thinking_budget", 8192)),
            "needle_sizes": [int(x) for x in p["needle_sizes"]], "web_max": int(p.get("web_max", 10)),
            "counts": {k: ("all" if v is None else int(v)) for k, v in p["counts"].items()}}


def counts_for(profile: str) -> dict[str, int | None]:
    """Counts for every registered benchmark: your own benchmarks default to all of their items."""
    counts = {k: v for k, v in PROFILES[profile]["counts"].items() if k in REGISTRY}
    for k, b in REGISTRY.items():
        counts.setdefault(k, None if b.source == "custom" else 0)
    return counts


def resolve_counts(profile: str, only: list[str] | None = None, overrides: dict | None = None) -> dict[str, int | None]:
    counts = counts_for(profile)
    if overrides:
        counts.update({k: v for k, v in overrides.items() if k in counts})
    if only is not None:
        counts = {k: v for k, v in counts.items() if k in only}
    return {k: v for k, v in counts.items() if v is None or v > 0}
