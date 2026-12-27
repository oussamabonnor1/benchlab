"""Looking at the benchmarks and their questions, editing them, and making your own."""
from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from .. import userdata
from ..core import REGISTRY, Benchmark, Item, RunContext
from ..explain import HOW
from ..profiles import PROFILES, counts_for
from . import App, answer_with

PACKAGE = Path(__file__).resolve().parent.parent


class Override(BaseModel):
    """Leave a question out or put it back, change its text or answer, or undo that (reset)."""
    item_id: str
    excluded: bool | None = None
    prompt: str | None = None
    expected: Any = None
    reset: bool = False


class Copy(BaseModel):
    name: str = ""
    n: int | None = Field(default=None, ge=1)
    seed: int = 1234
    profile: str = "medium"


def find(key: str) -> Benchmark:
    if key not in REGISTRY:
        raise HTTPException(404, f"There is no benchmark {key!r}.")
    return REGISTRY[key]


def _picture(b: Benchmark, ctx: RunContext, item_id: str) -> Path | None:
    path = b.picture(ctx, item_id) if hasattr(b, "picture") else None
    return path if path and path.is_file() else None


def routes(app: App) -> APIRouter:
    api = APIRouter(prefix="/api")
    items_of: dict[tuple, list[Item]] = {}      # finite sets don't change: the last few lists are kept

    def context(profile: str = "medium") -> RunContext:
        return RunContext(data_dir=app.settings.data_dir, profile=PROFILES.get(profile) or PROFILES["medium"])

    def questions(b: Benchmark, seed: int, n: int, profile: str) -> list[Item]:
        if b.source == "procedural":
            return b.items(n, seed, context(profile))
        k = (b.key, seed, profile)
        if k not in items_of:
            while len(items_of) >= 8:
                items_of.pop(next(iter(items_of)), None)
            items_of[k] = b.items(None, seed, context(profile))
        return items_of[k]

    @api.get("/benchmarks/{key}")
    def about(key: str):
        b = find(key)
        made, graded = HOW.get(key, (b.description, b.reference))
        changed = userdata.overrides(key)
        folder = b.folder(context()) if b.source == "dataset" else None
        source_file = None
        if b.source != "custom":
            file, line = inspect.getsourcefile(type(b)), inspect.getsourcelines(type(b))[1]
            source_file = f"{Path(file).resolve().relative_to(PACKAGE.parent)}:{line}"
        return {**b.info(), "how_made": made, "how_graded": graded, "custom": userdata.is_custom(key),
                "spec": userdata.custom_spec(key), "excluded": len(changed["exclude"]), "edited": len(changed["edits"]),
                "data_path": str(folder) if folder and folder.exists() else None, "source_file": source_file,
                "counts": {p: counts_for(p).get(key) for p in PROFILES}}

    @api.get("/benchmarks/{key}/items")
    def items(key: str, seed: int = 1234, n: int = Query(12, ge=1, le=100), offset: int = Query(0, ge=0),
              limit: int = Query(50, ge=1, le=200), q: str = "", profile: str = "medium"):
        b = find(key)
        with answer_with(500, OSError, RuntimeError, ValueError):      # e.g. not downloaded yet, and offline
            found = questions(b, seed, n, profile)
        changed = userdata.overrides(key)
        if q := q.lower():
            found = [it for it in found if q in it.id.lower() or q in userdata.prompt_of(it).lower()]
        out = []
        for it in found[offset: offset + limit]:
            edit = changed["edits"].get(it.id) or {}
            expected, editable = userdata.json_safe(edit.get("expected", it.expected))
            out.append({"id": it.id, "system": next((m.get("content") for m in it.messages if m.get("role") == "system"), ""),
                        "prompt": edit.get("prompt", userdata.prompt_of(it)), "expected": expected,
                        "expected_editable": editable, "meta": userdata.json_safe(it.meta)[0], "picture": bool(it.images),
                        "tools": [t.get("function", t).get("name") for t in it.tools or []],
                        "context_tokens": it.context_tokens, "excluded": it.id in changed["exclude"], "edited": bool(edit)})
        return {"total": len(found), "items": out}

    @api.get("/benchmarks/{key}/source", response_class=PlainTextResponse)
    def source(key: str):
        b = find(key)
        if userdata.is_custom(key):
            return json.dumps(userdata.custom_spec(key), indent=2, ensure_ascii=False)
        return inspect.getsource(type(b))

    @api.put("/benchmarks/{key}/override")
    def override(key: str, body: Override):
        b = find(key)
        if b.source == "procedural":
            raise HTTPException(400, "Generated questions change with every seed - make an editable copy instead.")
        changed, iid = userdata.overrides(key), body.item_id
        if body.excluded is not None:
            changed["exclude"] = [x for x in changed["exclude"] if x != iid] + [iid] * body.excluded
        if body.reset:
            changed["edits"].pop(iid, None)
        elif edit := body.model_dump(include=body.model_fields_set & {"prompt", "expected"}):
            changed["edits"][iid] = {**changed["edits"].get(iid, {}), **edit}
        with answer_with(400, ValueError, RuntimeError):
            userdata.save_overrides(key, changed, known={it.id for it in questions(b, 1234, 0, "medium")})
        return {"ok": True}

    @api.delete("/benchmarks/{key}/override")
    def undo_changes(key: str):
        find(key)
        userdata.save_overrides(key, {"exclude": [], "edits": {}})
        return {"ok": True}

    @api.post("/benchmarks/{key}/copy")
    def copy(key: str, body: Copy):
        b = find(key)
        with answer_with(400, ValueError, RuntimeError):
            new_key = userdata.copy_builtin(key, body.name, body.n, body.seed, context(body.profile))
        items_of.clear()
        return {"key": new_key, "name": REGISTRY[new_key].name, "from": b.name}

    @api.put("/custom-benchmarks")
    def save_own(body: dict):
        with answer_with(400, ValueError):
            key = userdata.save_custom(body, app.settings.data_dir)
        items_of.clear()
        return {"key": key}

    @api.delete("/custom-benchmarks/{key}")
    def delete_own(key: str):
        if not userdata.is_custom(key):
            raise HTTPException(400, "Only your own benchmarks can be deleted.")
        userdata.delete_custom(key)
        items_of.clear()
        return {"ok": True}

    @api.get("/picture/{key}/{item_id}")
    def picture(key: str, item_id: str):
        """The picture a Vision question is about."""
        path = _picture(find(key), context(), item_id)
        if not path:
            raise HTTPException(404, "There is no picture.")
        return FileResponse(path, headers={"Cache-Control": "max-age=86400"})

    return api
