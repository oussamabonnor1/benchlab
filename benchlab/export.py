"""A run as a file to keep or share: Markdown, or one HTML page that needs nothing else (and prints to PDF)."""
from __future__ import annotations

import datetime
import math
import re
from html import escape
from pathlib import Path

from . import limits
from .core import CATEGORIES
from .effort import LABELS
from .hardware import short as short_hardware
from .profiles import PROFILES
from .report import USE_CASES

STATIC = Path(__file__).parent / "static"


def pct(x: float | None) -> str:
    """0.625 -> 63, as the page shows it (Python's own rounding would say 62)."""
    return "–" if x is None else str(math.floor(x * 100 + 0.5))


def _servers(run: dict) -> list[str]:
    return run.get("backends") or [run["backend"]]


def to_markdown(rep: dict) -> str:
    run = rep["run"]
    name = lambda m: _md(_name(m["model"]) + (f" ({m['backend']})" if len(_servers(run)) > 1 else ""))  # noqa: E731
    lines = [f"# Bench Lab run #{run['id']} — profile **{_md(PROFILES.get(run['profile'], {}).get('label', run['profile']))}**, "
             f"thinking **{LABELS.get(run['thinking'], run['thinking'])}**, "
             f"server **{' + '.join(_servers(run))}**", ""]
    if run["hardware"]:
        lines += [f"Computer: {short_hardware(run['hardware'])}", ""]
    cats = [k for k in USE_CASES if any(k in m["use_cases"] for m in rep["models"])]
    lines.append("| Model | Overall | " + " | ".join(USE_CASES[c]["label"] for c in cats) + " | tok/s |")
    lines.append("|---|---|" + "---|" * len(cats) + "---|")
    for m in rep["models"]:
        tps = m["speed"]["tokens_per_sec"]
        cells = [name(m), f"**{pct(m['overall'])}**",
                 *(pct(m["use_cases"].get(c, {}).get("score")) for c in cats), f"{tps:.0f}" if tps else "–"]
        lines.append(f"| {' | '.join(cells)} |")
    lines += ["", "## Per benchmark (score, 95% CI, n)", ""]
    for m in rep["models"]:
        lines.append(f"### {name(m)}")
        for b in sorted(m["benchmarks"].values(), key=lambda b: b["category"]):
            lines.append(f"- {b['name']}: **{pct(b['score'])}%** "
                         f"({pct(b['ci'][0])}–{pct(b['ci'][1])}, n={b['n']})"
                         + (f" — {b['errors']} errors" if b["errors"] else ""))
        lines.append("")
    return "\n".join(lines)


def _name(model: str) -> str:
    """A model's name to share: some servers use the path of its file, which says too much about your computer."""
    parts = re.split(r"[/\\]", model)
    return parts[-1] if len(parts) > 2 else model


def _md(text: str) -> str:
    """A name in Markdown, which would take <...> or a table's | in it as its own."""
    return re.sub(r"([<&|\\`*\[])", r"\\\1", text)


def _heat(x):
    """The class in static/heat.css, as in static/js/limits.js."""
    if x is None:
        return ""
    shades = zip(limits.CURRENT["scores"], ("light", "dark", "amber"), strict=True)
    return f"heat-{next((shade for start, shade in shades if int(pct(x)) >= start), 'red')}"


def _meter(x):
    n = sum(x is not None and int(pct(x)) >= start for start in limits.CURRENT["bars"])
    bars = "".join(f'<rect class="{"on" if i < n else ""}" x="{1 + i * 6}" y="{14 - h}" width="4" height="{h}" rx="1.2"/>'
                   for i, h in enumerate((5, 8, 11, 14)))
    return f'<svg class="sm b{n}" viewBox="0 0 24 18">{bars}<rect class="pl" x="0" y="15" width="24" height="2.2" rx="1"/></svg>'


def to_html(rep: dict, print_now: bool = False) -> str:
    """A single self-contained HTML file for one run (no external files), light/dark aware, printable to PDF."""
    run, models = rep["run"], rep["models"]
    on = lambda m: f" ({m['backend']})" if len(_servers(run)) > 1 else ""  # noqa: E731
    short = lambda m: escape(m["model"].split("/")[-1].replace("-GGUF", "").replace("-gguf", "") + on(m))  # noqa: E731
    head = lambda names: "".join(f"<th class='num'>{n}</th>" for n in names)  # noqa: E731
    score = lambda x, more="": f"<td class='h {_heat(x)}'>{pct(x)}{more}</td>"  # noqa: E731
    facts = [datetime.datetime.fromtimestamp(run["created"]).strftime("%d %b %Y, %H:%M"),
             f"profile <b>{escape(PROFILES.get(run['profile'], {}).get('label', run['profile']))}</b>",
             f"thinking <b>{escape(LABELS.get(run['thinking'], run['thinking']))}</b>",
             f"server {escape(' + '.join(_servers(run)))}", f"seed {run['seed']}"]
    computer = f"<br>Computer: {escape(short_hardware(run['hardware']))}" if run["hardware"] else ""
    groups = [k for k in USE_CASES if any(k in m["use_cases"] for m in models)]
    style = "".join((STATIC / name).read_text() for name in ("export.css", "heat.css"))
    out = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
           "<meta name='viewport' content='width=device-width,initial-scale=1'>",
           f"<title>Bench Lab run #{run['id']}</title>",
           f"<style>{style}</style></head><body><div class='wrap'>",
           "<button class='btn no-print' onclick='print()'>Save as PDF</button>",
           f"<header>{(STATIC / 'logo.svg').read_text()}<h1>Bench Lab · run #{run['id']}</h1></header>",
           f"<p class='meta'>{' · '.join(facts)}{computer}</p>",
           "<h2>Rankings</h2><table><tr><th>Rank</th><th>Model</th><th>Overall</th>",
           head(escape(USE_CASES[g]["label"]) for g in groups), "<th class='num'>tok/s</th></tr>"]
    for i, m in enumerate(models, 1):
        tps = m["speed"]["tokens_per_sec"]
        out += [f"<tr><td>{i}</td><td title='{escape(_name(m['model']))}'><b>{short(m)}</b></td>",
                f"<td><span class='ov'>{_meter(m['overall'])}{pct(m['overall'])}</span></td>",
                *(score(m["use_cases"].get(g, {}).get("score")) for g in groups),
                f"<td class='num'>{round(tps) if tps else '–'}</td></tr>"]
    out += ["</table><h2>Every benchmark</h2>",
            "<p class='meta'>Score out of 100, with the 95% confidence range and the number of questions.</p>",
            f"<table><tr><th>Benchmark</th>{head(map(short, models))}</tr>"]
    benches = {k: b for m in models for k, b in m["benchmarks"].items()}
    category = None
    for k, about in sorted(benches.items(), key=lambda kb: (kb[1]["category"], kb[0])):
        if about["category"] != category:
            category = about["category"]
            out.append(f"<tr class='cat'><td colspan='{len(models) + 1}'>{escape(CATEGORIES.get(category, category))}</td></tr>")
        cells = [score(b["score"], f"<span class='ci'>{pct(b['ci'][0])}–{pct(b['ci'][1])} · n={b['n']}</span>") if b
                 else "<td class='h'>–</td>" for b in (m["benchmarks"].get(k) for m in models)]
        out.append(f"<tr><td>{escape(about['name'])}</td>{''.join(cells)}</tr>")
    bars = ", ".join(f"{4 - i} from {start}" for i, start in enumerate(limits.CURRENT["bars"]))
    out.append("</table><p class='foot'>Made with Bench Lab. Every answer was graded by code, not by another AI. "
               f"Overall bars: {bars}, none below.</p></div>")
    if print_now:
        out.append("<script>addEventListener('load',()=>setTimeout(()=>print(),300))</script>")
    out.append("</body></html>")
    return "".join(out)
