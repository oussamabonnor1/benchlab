"""Turn raw per-item results into scores, use-case ratings and speed stats."""
from __future__ import annotations

import statistics
from collections import defaultdict

from .backends.base import quant_in
from .core import CATEGORIES, REGISTRY, RETIRED, wilson_interval
from .db import time_taken

# What you'd actually use a local model for -> which benchmarks matter (weights renormalised if some missing)
USE_CASES = {
    "writing": {"label": "Writing & rewriting",
                "weights": {"ifeval": 0.45, "faitheval": 0.4, "text_ops": 0.15}},
    "facts": {"label": "Quick facts & trivia",
              "weights": {"trivia": 0.4, "mmlu_pro": 0.3, "truthfulqa": 0.2, "arc": 0.1}},
    "coding": {"label": "Coding helper",
               "weights": {"code_tasks": 0.2, "humaneval": 0.175, "mbpp": 0.125, "code_elixir": 0.125, "code_rust": 0.125,
                           "code_go": 0.125, "code_js": 0.125}},
    "numbers": {"label": "Math & numbers",
                "weights": {"arithmetic": 0.25, "gsm_plus": 0.25, "gsm8k": 0.3, "math500": 0.2}},
    "automation": {"label": "Automation (JSON & tools)",
                   "weights": {"json_extract": 0.5, "bfcl": 0.5}},
    "reasoning": {"label": "Reasoning, dates & logic",
                  "weights": {"calendar": 0.15, "date_math": 0.2, "web_of_lies": 0.2, "zebra": 0.2, "bbh": 0.25}},
    "documents": {"label": "Long documents", "weights": {"ruler": 1.0}},
    "vision": {"label": "Vision (pictures)", "weights": {"mmstar": 0.5, "countbench": 0.5}},
    "threed": {"label": "3D scenes & games", "weights": {"threejs": 1.0}},
}

def _with_retired(have: dict) -> dict:
    """Old runs used tests that were replaced since. Where the new one hasn't been run, the old one stands in for it."""
    out = {k: v for k, v in have.items() if k not in RETIRED}
    for key in have.keys() & RETIRED.keys():
        out.setdefault(RETIRED[key].replaced_by, have[key])
    return out


# Benchmark category -> the use case a benchmark of that category counts towards (for your own benchmarks)
CATEGORY_USE_CASE = {"coding": "coding", "math": "numbers", "reasoning": "reasoning", "knowledge": "facts",
                     "instructions": "writing", "writing": "writing", "structured": "automation", "longctx": "documents",
                     "vision": "vision", "threed": "threed"}


def use_case_weights(uc: str, benches=None) -> dict[str, float]:
    """The built-in weights, plus any benchmark not named in a use case (e.g. one you made), counted in the use case
    of its category with an average weight."""
    base = dict(USE_CASES[uc]["weights"])
    named = {b for u in USE_CASES.values() for b in u["weights"]}
    avg = sum(base.values()) / len(base)
    for key in (benches if benches is not None else REGISTRY):
        b = REGISTRY.get(key)
        if b and key not in named and CATEGORY_USE_CASE.get(b.category) == uc:
            base[key] = avg
    return base


def _weighted(scores: dict[str, float], weights: dict[str, float]) -> float | None:
    have = {k: w for k, w in weights.items() if k in scores}
    if not have:
        return None
    tot = sum(have.values())
    return sum(scores[k] * w for k, w in have.items()) / tot


def summarize(rows: list[dict]) -> dict:
    """rows: the results of one model in one run. Returns the score card."""
    by_bench: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if not r["error"]:           # a failed request says nothing about the model; resuming the run asks it again
            by_bench[r["bench"]].append(r)

    benches = {}
    for key, rs in by_bench.items():
        n = len(rs)
        s = sum(r["score"] for r in rs)
        lo, hi = wilson_interval(s, n)
        errors = sum(1 for r in rows if r["bench"] == key and r["error"])
        b = REGISTRY.get(key) or RETIRED.get(key)
        benches[key] = {"key": key, "score": s / n, "n": n, "ci": [lo, hi], "errors": errors,
                        "name": b.name if b else key, "category": b.category if b else "other",
                        "avg_tokens": statistics.mean([r["completion_tokens"] or 0 for r in rs]),
                        "avg_time": statistics.mean([r["total_time"] or 0 for r in rs]), **_misses(rs)}

    cats: dict[str, list[float]] = defaultdict(list)
    for v in benches.values():
        cats[v["category"]].append(v["score"])
    categories = {c: {"score": statistics.mean(v), "name": CATEGORIES.get(c, c), "benchmarks": len(v)}
                  for c, v in cats.items()}

    flat = _with_retired({k: v["score"] for k, v in benches.items()})
    use_cases = {}
    for k, uc in USE_CASES.items():
        weights = use_case_weights(k, flat)
        sc = _weighted(flat, weights)
        if sc is not None:
            use_cases[k] = {"label": uc["label"], "score": sc,
                            "coverage": sum(w for b, w in uc["weights"].items() if b in flat)}

    ok = [r for r in rows if not r.get("error") and r["completion_tokens"]]
    # an answer that arrived in one piece (often a call to a tool) doesn't say how fast it was written
    tps = [r["completion_tokens"] / writing for r in ok
           if r["completion_tokens"] > 5 and (writing := (r["total_time"] or 0) - (r["ttft"] or 0)) > 0.05]
    median = lambda xs: statistics.median(xs) if xs else None  # noqa: E731
    speed = {
        "tokens_per_sec": median(tps),
        "median_latency": median([r["total_time"] for r in ok if r["total_time"] is not None]),
        "median_ttft": median([r["ttft"] for r in ok if r["ttft"] is not None]),
        "total_time": sum(r["total_time"] or 0 for r in rows),
        "total_output_tokens": sum(r["completion_tokens"] or 0 for r in rows),
        "items": len(rows),
        "errors": sum(1 for r in rows if r.get("error")),
        **_misses(rows),
    }
    # Overall = plain average of the use cases, the same columns the leaderboard shows. A model that can't
    # read pictures has no Vision score, so that column doesn't count against it.
    counted = [u["score"] for u in use_cases.values()]
    overall = statistics.mean(counted) if counted else None
    return {"overall": overall, "categories": categories, "benchmarks": benches, "use_cases": use_cases,
            "speed": speed}


def _misses(rows: list[dict]) -> dict:
    scores = [r["score"] for r in rows if not r.get("error")]
    return {"wrong": sum(s <= 0 for s in scores), "partly": sum(0 < s < 0.999 for s in scores)}


def _effort(run: dict, model: str, rows: list[dict]) -> dict:
    """What a model needed for its answers in one run, without loading it. rows: those answers."""
    info = next((m["info"] for m in run["models"] if m["model"] == model), {})
    return {"asked": len(rows), "energy_wh": info.get("gpu_energy_wh"),
            "time_taken": time_taken(info, run["config"], sum(r["total_time"] or 0 for r in rows))}


def run_report(db, run_id: int) -> dict:
    run = db.run(run_id)
    rows = db.results(run_id=run_id)
    by_model: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_model[r["model"]].append(r)
    models = []
    for m in run["models"]:
        mine = by_model.get(m["model"], [])
        card = summarize(mine)
        card["speed"].update(hardware=run["hardware"] or None, **_effort(run, m["model"], mine))
        # a run from before the quantization was kept, or a server that doesn't tell: the model's name often does
        info = {**m["info"], "gguf_variant": m["info"].get("gguf_variant") or quant_in(m["model"])}
        card.update({"model": m["model"], "status": m["status"], "info": info})
        models.append(card)
    models.sort(key=lambda c: -(c["overall"] or -1))
    return {"run": run, "models": models}


def leaderboard(db, number: dict[int, int]) -> list[dict]:
    """Every model of every run, newest run first: its report there, and what the run was. The page picks one per model.
    number: the one each run goes by (joined.py)."""
    hidden = set(db.hidden())
    out = []
    for run in db.runs():
        of_run = {k: run[k] for k in ("backend", "thinking", "profile")}
        for card in run_report(db, run["id"])["models"]:
            info = card["info"]
            if card["speed"]["items"] and (run["backend"], card["model"], run["thinking"]) not in hidden:
                out.append({**card, **of_run, "run": run["id"], "number": number[run["id"]],
                            "off_thinking": info.get("answers_with_thinking"),
                            "no_vision": info.get("vision") is False, "no_tools": info.get("tools") is False})
    return out


def mosaic(run: dict, planned: list[dict], answers: list[tuple]) -> dict:
    """One square per question for the Live mosaic: answered ones with their score, the rest still to come."""
    benches = {b["key"]: {"key": b["key"], "name": b["name"], "n": b["n"]} for b in planned}
    models: dict[str, dict] = {m: {} for m in run["config"].get("models", [])}
    last = None
    for _, model, bench, item_id, score, err in answers:
        models.setdefault(model, {}).setdefault(bench, []).append([item_id, round(score, 3), 1 if err else 0])
        last = {"model": model, "bench": bench, "item_id": item_id}
    asked = {k: max(len(c.get(k, [])) for c in models.values()) for c in models.values() for k in c}
    for k, n in asked.items():     # answered but no longer in the plan: still gets a strip
        known = REGISTRY.get(k) or RETIRED.get(k)
        b = benches.setdefault(k, {"key": k, "name": known.name if known else k, "n": 0})
        b["n"] = max(b["n"], n)
    if run["status"] == "done":    # a finished run shows what it asked, not what today's profile would ask
        benches = {k: {**benches[k], "n": n} for k, n in asked.items()}
    order = {k: i for i, k in enumerate(REGISTRY)}
    info = {m["model"]: m for m in run["models"]}
    needs = lambda k, what: k in REGISTRY and getattr(REGISTRY[k], what)  # noqa: E731
    return {"benches": [{**b, "vision": needs(k, "needs_vision"), "tools": needs(k, "needs_tools")}
                        for k, b in sorted(benches.items(), key=lambda kv: order.get(kv[0], len(order)))],
            "last": last,
            "models": [{"model": m, "status": info[m]["status"] if m in info else "waiting", "cells": c,
                        "no_vision": m in info and info[m]["info"].get("vision") is False,
                        "no_tools": m in info and info[m]["info"].get("tools") is False} for m, c in models.items()]}
