"""Runs of the same models on the same questions, on different servers, are one run: it has the number of the first, and
each server's answers. They are only joined when they're read: what is saved stays as it was, run by run."""
from __future__ import annotations

import json
import re

from .backends.base import quant_in
from .backends.openai import STRATA_PACK
from .report import mosaic, run_report


def _model_key(m: dict) -> str:
    """The same for one model on every server: "unsloth/Qwen4-35B-A3B-GGUF" is "Qwen Qwen4-35B-A3B UD-Q4_K_XL" in Strata."""
    name = m["model"]
    base, *last = re.split(r"[\s:@](?=[^\s:@]+$)", name)
    if last and (quant_in(last[0]) or STRATA_PACK.search(last[0].lower())):
        name = base
    name = re.sub(r"[-_.]gguf$", "", re.split(r"[/\\]", name)[-1], flags=re.I)
    words = [w for w in name.split() if re.match(r"[a-z].*-", w, re.I)]      # the file's own name, after its maker's
    return f"{words[-1] if words else name} {m['info'].get('gguf_variant') or quant_in(m['model'])}".lower()


def _key(run: dict) -> str | None:
    """What two runs must share to be one. None: a run that isn't finished, or has questions to ask again, is on its own."""
    if run["status"] != "done" or run["n_errors"] or not run["n_results"] or any(m["status"] != "done" for m in run["models"]):
        return None
    return json.dumps([run["profile"], run["thinking"], run["seed"], run["config"].get("temperature") or 0, run["hardware"],
                       run["n_results"], sorted(map(_model_key, run["models"]))], sort_keys=True)


def _join(runs: list[dict]) -> dict:
    """runs: the parts of one run, oldest first."""
    first, last = runs[0], runs[-1]
    return {**first, "parts": [r["id"] for r in runs], "backends": [r["backend"] for r in runs],
            "started": first["created"], "created": last["created"], "finished": last["finished"],
            "models": [{**m, "backend": r["backend"]} for r in runs for m in r["models"]],
            "note": " · ".join(dict.fromkeys(r["note"] for r in runs if r["note"])),
            **{k: sum(r[k] for r in runs) for k in ("n_results", "n_errors", "elapsed")}}


def joined_runs(db) -> list[dict]:
    """Every run, the one with the newest answers first."""
    asked: dict[int, set] = {}

    def questions(run: dict) -> set:
        if run["id"] not in asked:
            asked[run["id"]] = db.questions(run["id"])
        return asked[run["id"]]

    groups: list[tuple[str | None, list[dict]]] = []
    for run in reversed(db.runs()):
        key = _key(run)
        home = next((g for k, g in groups if key and k == key and run["backend"] not in [r["backend"] for r in g]
                     and questions(g[0]) == questions(run)), None)
        if home:
            home.append(run)
        else:
            groups.append((key, [run]))
    return sorted((_join(g) for _, g in groups), key=lambda r: -r["parts"][-1])


def joined_run(db, run_id: int) -> dict | None:
    """The run that has these answers."""
    run = db.run(run_id)
    if run is None or _key(run) is None:      # nothing to look for: a run in progress is asked for often
        return run and _join([run])
    return next(r for r in joined_runs(db) if run_id in r["parts"])


def joined_report(db, run: dict) -> dict:
    cards = [{**card, "run_id": part, "backend": backend} for part, backend in zip(run["parts"], run["backends"], strict=True)
             for card in run_report(db, part)["models"]]
    return {"run": run, "models": sorted(cards, key=lambda c: -(c["overall"] or -1))}


def joined_mosaic(db, run: dict, planned: list[dict]) -> dict:
    """The parts asked the same questions, so the first one's list of benchmarks is that of all."""
    parts = []
    for part, backend in zip(run["parts"], run["backends"], strict=True):
        squares = mosaic(db.run(part), planned, db.answered(part))
        for of_part in (*squares["models"], *filter(None, [squares["last"]])):
            of_part.update(run_id=part, backend=backend)
        parts.append(squares)
    return {**parts[0], "last": parts[-1]["last"], "models": [m for p in parts for m in p["models"]]}
