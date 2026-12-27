"""Your own benchmarks and your edits to the built-in ones, stored as plain JSON under custom/.

custom/benchmarks/<key>.json   a benchmark you wrote (or an editable copy of a built-in one)
custom/overrides/<key>.json    edits to a built-in benchmark: {"exclude": [item ids], "edits": {id: {...}}}

Built-in files are never modified: delete an override file (or press "Reset" in the UI) to get the original back.
Anything wrong with these files, or with what the UI sends, is a ValueError with a message for the user.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import logging
import re
import threading
from collections.abc import Collection
from pathlib import Path

from .benchmarks.common import CODE_ONLY, LETTERS, answer_text, compared, final_text, grade_python, need_language, pick_letter
from .config import HOME
from .core import (
    CATEGORIES,
    REGISTRY,
    RETIRED,
    Benchmark,
    Grade,
    Item,
    extract_answer,
    normalize_text,
    numbers_equal,
    parse_number,
    rng_for,
    same_text,
    user,
)
from .datasets_dl import read_json, write_json

logger = logging.getLogger(__name__)
CUSTOM_DIR = HOME / "custom"
BENCH_DIR = CUSTOM_DIR / "benchmarks"
OVR_DIR = CUSTOM_DIR / "overrides"
_lock = threading.Lock()

# Simple graders for benchmarks written by hand in the UI
GRADERS = {
    "alias": "Short answer: correct if it matches any accepted answer (case, accents and punctuation ignored)",
    "number": "Number: correct if the final number equals the expected one (1,000 = 1000; 0.5 = 1/2)",
    "choice": "Multiple choice: the model answers with a letter",
    "contains": "Contains: correct if the reply contains any accepted text anywhere",
    "regex": "Pattern: correct if the final answer matches a regular expression",
    "python": "Python: the reply's code must pass your test code (run in the sandbox)",
}


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def _path(folder: Path, key: str) -> Path:
    if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9_]{1,48}", key):
        raise ValueError("a benchmark's key must be 1 to 48 lowercase letters, digits and _")
    return folder / f"{key}.json"


def _read(path: Path) -> dict:
    """The file's contents, {} if there is no such file."""
    try:
        data = read_json(path)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f"{path.name} can't be read: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must hold a JSON object")
    return data


def json_safe(v) -> tuple[object, bool]:
    """(value usable in JSON, whether it survives a JSON round trip unchanged)."""
    try:
        return v, json.loads(json.dumps(v)) == v
    except (TypeError, ValueError):
        return json.loads(json.dumps(v, default=str)), False


def _picture(name: str, data_dir: Path) -> Path:
    """A picture of a question. Pictures are sent to the model server, so only Bench Lab's own downloads qualify."""
    folder = Path(data_dir).resolve()
    path = (folder / name).resolve()       # older copies hold the full path, which then simply replaces the folder
    if not path.is_relative_to(folder):
        raise ValueError(f"picture {name!r} is outside Bench Lab's data folder ({folder})")
    if not path.is_file():
        raise ValueError(f"picture {name!r} doesn't exist")
    return path


# ---------------------------------------------------------------------------
# Overrides for built-in benchmarks
# ---------------------------------------------------------------------------

def _read_overrides(key: str) -> dict:
    path = _path(OVR_DIR, key)
    d = {"exclude": [], "edits": {}, **_read(path)}
    if not (isinstance(d["exclude"], list) and all(isinstance(x, str) for x in d["exclude"])
            and isinstance(d["edits"], dict) and all(isinstance(e, dict) and isinstance(e.get("prompt", ""), str)
                                                     for e in d["edits"].values())):
        raise ValueError(f'{path.name} must look like {{"exclude": [question ids], "edits": {{question id: {{...}}}}}}')
    return d


def overrides(key: str) -> dict:
    """Your changes to a benchmark, for showing them. An unreadable file counts as none (load_custom reports it)."""
    try:
        return _read_overrides(key)
    except ValueError as e:
        logger.warning("%s", e)
        return {"exclude": [], "edits": {}}


def save_overrides(key: str, d: dict, known: Collection[str] | None = None) -> None:
    """known: the ids of the benchmark's questions, to refuse changes to one that doesn't exist."""
    path = _path(OVR_DIR, key)
    with _lock:
        if not d["exclude"] and not d["edits"]:
            path.unlink(missing_ok=True)
            return
        old = _read_overrides(key)       # a file that can't be read isn't replaced: it may only need a comma
        new = {*d["exclude"], *d["edits"]} - {*old["exclude"], *old["edits"]}
        if known is not None and (unknown := new.difference(known)):
            raise ValueError(f"there is no question {min(unknown)!r}")
        if any(not isinstance(e.get("prompt", ""), str) for e in d["edits"].values()):
            raise ValueError("a question must be text")
        CUSTOM_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(path, {"exclude": sorted(set(d["exclude"])), "edits": d["edits"]}, indent=2)


def _question(item: Item) -> dict:
    """The message that asks the question: the last one from the user."""
    return next((m for m in reversed(item.messages) if m.get("role") == "user"), {})


def prompt_of(item: Item) -> str:
    return _question(item).get("content") or ""


def get_items(bench: Benchmark, n: int | None, seed: int, ctx) -> list[Item]:
    """Items for a run: the benchmark's own items with your exclusions and edits applied."""
    changes = _read_overrides(bench.key)
    exclude = set(changes["exclude"])
    items = [it for it in bench.items(None if n is None else n + len(exclude), seed, ctx) if it.id not in exclude][:n]
    for it in items:
        edit = changes["edits"].get(it.id, {})
        if "prompt" in edit:
            _question(it)["content"] = edit["prompt"]
        if "expected" in edit:
            it.expected = edit["expected"]
    return items


# ---------------------------------------------------------------------------
# Your own benchmarks
# ---------------------------------------------------------------------------

class CustomBenchmark(Benchmark):
    """A benchmark defined by a JSON file in custom/benchmarks (not auto-registered: no class-level key)."""
    source = "custom"

    def __init__(self, spec: dict):
        self.spec = spec
        self.key = spec["key"]
        self.name = spec.get("name") or self.key
        self.category = spec.get("category") if spec.get("category") in CATEGORIES else "knowledge"
        self.description = spec.get("description") or ""
        self.grader = spec["grader"]
        self.base = REGISTRY[self.grader[6:]] if self.grader.startswith("bench:") else None
        if self.base:
            self.needs_vision, self.needs_tools = self.base.needs_vision, self.base.needs_tools
            self.reference = f"Editable copy of “{self.base.name}” (graded the same way)"
        else:
            self.reference = "Your own benchmark · " + GRADERS[self.grader]
        self.default_max_tokens = int(spec.get("max_tokens") or (1536 if self.grader == "python" else 512))
        self.max_items = len(spec["items"])

    def info(self) -> dict:
        return {**super().info(), "grader": self.grader}

    def ensure_data(self, ctx):
        if self.base:
            self.base.ensure_data(ctx)
        elif self.grader == "python":
            need_language("python", ctx.log)

    # -- items ----------------------------------------------------------------
    def build_item(self, raw: dict, ctx) -> Item:
        if self.base:  # full copy of a built-in item
            raw = copy.deepcopy(raw)
            return Item(id=raw["id"], messages=raw["messages"], expected=raw.get("expected"),
                        meta=raw.get("meta") or {}, max_tokens=raw.get("max_tokens") or 1024, tools=raw.get("tools"),
                        context_tokens=raw.get("context_tokens") or 0,
                        images=[str(_picture(p, ctx.data_dir)) for p in raw.get("images") or []])
        prompt, choices = raw.get("question") or "", raw.get("choices") or []
        how = "Reply with a short answer, formatted as: ANSWER: <answer>"
        if self.grader == "choice":
            prompt += "\n\n" + "\n".join(f"{letter}) {c}" for letter, c in zip(LETTERS, choices))
            how = "Answer with the letter of the correct option, formatted as: ANSWER: <letter>"
        elif self.grader == "python":
            how = CODE_ONLY
        prompt += f"\n\n{self.spec.get('instruction') or how}"
        return Item(id=raw["id"], messages=user(prompt, self.spec.get("system")), expected=raw.get("answer"),
                    meta={"choices": choices, "tests": raw.get("tests") or ""}, max_tokens=self.default_max_tokens)

    def items(self, n, seed, ctx):
        raws = list(self.spec["items"])
        if self.spec.get("shuffle", True):
            rng_for(self.key, seed).shuffle(raws)
        return [self.build_item(r, ctx) for r in raws[:n]]

    # -- grading --------------------------------------------------------------
    def grade(self, item, resp, ctx):
        if self.base:
            return self.base.grade(item, resp, ctx)
        text = (answer_text if self.grader in ("python", "contains") else final_text)(resp, 400, raw=True)
        if self.grader == "python":
            return grade_python(text, item.meta["tests"])
        ans = extract_answer(text)
        exp = item.expected if isinstance(item.expected, list) else [item.expected]
        accepted = [str(x) for x in exp if x is not None and str(x) != ""]
        first = accepted[0] if accepted else "?"
        if self.grader == "alias":
            a = normalize_text(ans)
            return compared(any(same_text(ans, x) or (len(w := normalize_text(x)) > 3 and w in a) for x in accepted),
                            first, ans)
        if self.grader == "number":
            got = parse_number(ans)
            return compared(any(numbers_equal(got, parse_number(x)) for x in accepted), first, ans)
        if self.grader == "choice":
            got = pick_letter(text, [str(c) for c in item.meta["choices"]] or [""] * 4)
            return compared(bool(got) and got in [x.strip(" ()[].").upper()[:1] for x in accepted], ", ".join(accepted), got)
        if self.grader == "contains":
            hit = next((x for x in accepted if x.lower() in text.lower()), "")
            return Grade(float(bool(hit)), f"found “{hit}”" if hit else f"none of {accepted} found", hit)
        try:
            ok = bool(ans) and any(re.search(p, ans, re.I) for p in accepted)
        except re.error as e:
            return Grade(0.0, f"bad pattern: {e}", ans)
        return Grade(float(ok), f"pattern {first} vs {ans or '(nothing)'}", ans)


_ITEM_FIELDS = {"question": str, "tests": str, "choices": list, "messages": list, "meta": dict, "tools": list,
                "images": list, "max_tokens": int, "context_tokens": int}
_CALLED = {str: "text", list: "a list", dict: "an object", int: "a whole number"}


def _check_types(where: str, d: dict, fields: dict[str, type]) -> None:
    for name, kind in fields.items():
        if d.get(name) is not None and not isinstance(d[name], kind):
            raise ValueError(f"{where}{name} must be {_CALLED[kind]}")


def _checked(spec: dict) -> dict:
    """A copy of the benchmark that's safe to use: right types, a grader that exists, a unique id for every question."""
    spec = {"grader": "alias", **copy.deepcopy(spec)}
    _check_types("", spec, {"name": str, "description": str, "instruction": str, "system": str, "grader": str,
                            "category": str, "items": list})
    grader = spec["grader"]
    if grader not in GRADERS and not (grader and grader.startswith("bench:") and grader[6:] in REGISTRY
                                      and grader[6:] != spec["key"]):
        raise ValueError(f"unknown grader {grader}")
    try:
        int(spec.get("max_tokens") or 0)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("max_tokens must be a whole number") from None
    seen = set()
    spec["items"] = spec.get("items") or []
    for i, it in enumerate(spec["items"], 1):
        if not isinstance(it, dict):
            raise ValueError(f"question {i} must be an object")
        _check_types(f"question {i}: ", it, _ITEM_FIELDS)
        if len(it.get("choices") or []) > len(LETTERS):
            raise ValueError(f"question {i} has more than {len(LETTERS)} options")
        if not all(isinstance(p, str) for p in it.get("images") or []):
            raise ValueError(f"question {i}: images must be file names")
        if grader.startswith("bench:") and not (it.get("messages") and all(
                isinstance(m, dict) and isinstance(m.get("content"), str) for m in it["messages"])):
            raise ValueError(f"question {i} has no messages")
        it["id"] = str(it.get("id") or f"q{i}")
        while it["id"] in seen:
            it["id"] += "_"
        seen.add(it["id"])
    return spec


_custom_keys: set[str] = set()


def load_custom() -> list[str]:
    """(Re)register every custom benchmark; returns problems found, with your edits to the built-in ones too."""
    problems, specs = [], []
    for k in _custom_keys:
        REGISTRY.pop(k, None)
    _custom_keys.clear()
    for f in sorted(BENCH_DIR.glob("*.json")):
        try:
            specs.append((f, _read(f)))
        except ValueError as e:
            problems.append(str(e))

    def order(entry) -> int:      # a copy may be graded by another of your own benchmarks, which then has to come first
        grader = str(entry[1].get("grader"))
        return 0 if not grader.startswith("bench:") else 1 if grader[6:] in REGISTRY else 2

    for f, spec in sorted(specs, key=order):
        try:
            key = spec.get("key")
            if _path(BENCH_DIR, key).name != f.name:
                raise ValueError(f"the key inside is {key!r}, which must be the file's name")
            if key in REGISTRY or key in RETIRED:
                raise ValueError(f"key {key!r} clashes with a built-in benchmark")
            REGISTRY[key] = CustomBenchmark(_checked(spec))
            _custom_keys.add(key)
        except ValueError as e:
            problems.append(f"{f.name}: {e}")
    for f in sorted(OVR_DIR.glob("*.json")):
        try:
            _read_overrides(f.stem)
        except ValueError as e:
            problems.append(f"your changes to a benchmark: {e}")
    return problems


def is_custom(key: str) -> bool:
    return key in _custom_keys


def custom_spec(key: str) -> dict | None:
    return _read(_path(BENCH_DIR, key)) if is_custom(key) else None


def _new_key(name: str) -> str:
    stem = key = "my_" + (re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "benchmark")
    count = 1
    while key in REGISTRY or _path(BENCH_DIR, key).exists():
        count += 1
        key = f"{stem}_{count}"
    return key


def save_custom(spec: dict, data_dir: Path) -> str:
    """Check and store a benchmark; returns its key. Its pictures may only come from `data_dir`."""
    if not isinstance(spec, dict):
        raise ValueError("a benchmark must be a JSON object")
    key = spec.get("key") or _new_key(str(spec.get("name") or ""))
    path = _path(BENCH_DIR, key)
    if (key in REGISTRY and not is_custom(key)) or key in RETIRED:
        raise ValueError(f"{key!r} is the name of a built-in benchmark")
    spec = _checked({**spec, "key": key})
    if spec.get("category") not in CATEGORIES:
        raise ValueError("pick a category")
    for it in spec["items"]:
        if it.get("images"):
            it["images"] = [str(_picture(p, data_dir).relative_to(Path(data_dir).resolve())) for p in it["images"]]
    with _lock:
        CUSTOM_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(path, spec, indent=2)
        load_custom()
    return key


def delete_custom(key: str) -> None:
    with _lock:
        _path(BENCH_DIR, key).unlink(missing_ok=True)
        load_custom()


def copy_builtin(key: str, name: str, n: int | None, seed: int, ctx) -> str:
    """Snapshot a benchmark's items into an editable custom benchmark graded by the original."""
    if key not in REGISTRY:
        raise ValueError(f"there is no benchmark {key!r}")
    base = REGISTRY[key]
    if n is None and base.source == "procedural":
        raise ValueError(f"{base.name} makes new questions without end, so say how many to copy")
    items = [dataclasses.asdict(it) for it in get_items(base, n, seed, ctx)]
    if not json_safe(items)[1]:
        raise ValueError(f"{base.name} items can't be stored as JSON, so they can't be copied")
    # A copy of a copy is graded by the original, so it keeps working when the first copy is deleted
    grader = base.grader if isinstance(base, CustomBenchmark) and base.base else f"bench:{key}"
    return save_custom({"key": _new_key(name or base.name), "name": name or f"{base.name} (my copy)",
                        "category": base.category, "description": base.description, "grader": grader, "shuffle": False,
                        "items": items}, ctx.data_dir)
