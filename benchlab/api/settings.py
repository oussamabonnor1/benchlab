"""Servers, profiles, thinking levels, this computer, and everything the page needs to know at the start."""
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException
from fastapi import Path as InPath
from pydantic import BaseModel, Field, field_validator

from .. import __version__, effort, hardware, limits, sandbox, toolchains, userdata
from ..backends import BackendError, KeyProblem, make_backend, trouble
from ..config import CONFIG_PATH, MODEL_HOST, BackendConfig, clean_url, forget_env_key, save_settings
from ..core import CATEGORIES, REGISTRY, RETIRED
from ..profiles import BUILTIN, PROFILES, apply_config, counts_for, profile_to_config
from ..report import USE_CASES, use_case_weights
from . import App, answer_with

logger = logging.getLogger(__name__)
PACKAGE = Path(__file__).parent.parent
ServerName = Annotated[str, InPath(pattern=r"^[a-zA-Z0-9_-]{1,32}$")]
ProfileKey = Annotated[str, InPath(pattern=r"^[a-z0-9_]{1,32}$")]


def newest_code() -> float:
    return max(f.stat().st_mtime for f in PACKAGE.rglob("*.py"))


STARTED_WITH = newest_code()


class Server(BaseModel):
    kind: Literal["unsloth", "ollama", "openai"] = "openai"
    base_url: str
    api_key: str = ""            # empty: keep the one we have
    clear_key: bool = False
    enabled: bool = True
    load_timeout: int = Field(default=600, ge=10, le=86400)
    load_context: int | None = Field(default=None, ge=0)       # None: keep what we have
    hardware: dict | None = None                               # the same

    @field_validator("base_url")
    @classmethod
    def an_address(cls, url: str) -> str:
        try:
            parsed = httpx.URL(url.strip())
        except httpx.InvalidURL as e:
            raise ValueError(f"{url!r} isn't an address: {e}") from None
        if parsed.scheme not in ("http", "https") or not parsed.host:
            raise ValueError("an address looks like http://127.0.0.1:1234")
        return url


class ApiKey(BaseModel):
    api_key: str


class Profile(BaseModel):
    label: str = Field(default="", max_length=60)
    summary: str = Field(default="", max_length=500)
    thinking_budget: int | None = Field(default=None, ge=256, le=262_144)
    web_max: int | None = Field(default=None, ge=3, le=30)
    needle_sizes: list[Annotated[int, Field(ge=500, le=500_000)]] = []
    counts: dict[str, Annotated[int, Field(ge=0)] | Literal["all", ""] | None] = {}


class Budgets(BaseModel):
    low: int | None = Field(default=None, ge=256, le=262_144)
    medium: int | None = Field(default=None, ge=256, le=262_144)
    high: int | None = Field(default=None, ge=256, le=262_144)


def routes(app: App) -> APIRouter:
    api, s = APIRouter(prefix="/api"), app.settings

    def hardware_info() -> dict:
        return {"detected": hardware.detect(), "custom": s.hardware, "current": hardware.current(s.hardware)}

    def server(name: str) -> BackendConfig:
        with answer_with(404, KeyError):
            return s.backend(name)

    @api.post("/restart")
    def restart():
        busy = HTTPException(409, "A run is going. Pause it or let it finish, then restart.")
        if not app.restart:
            raise HTTPException(409, "Bench Lab can't restart itself here. Stop it and start it again.")
        if app.runner.busy:
            raise busy
        # Try the new code first: if it can't start, this one had better stay
        try:
            subprocess.run([sys.executable, "-P", "-c", "import benchlab.cli, benchlab.server"], check=True,
                           capture_output=True, text=True, timeout=60)
        except subprocess.CalledProcessError as e:
            why = (e.stderr.strip().splitlines() or ["no reason given"])[-1]
            raise HTTPException(500, f"The new version doesn't start, so this one keeps running. {why}") from None
        except subprocess.TimeoutExpired:
            raise HTTPException(500, "The new version takes too long to start, so this one keeps running.") from None
        if app.runner.busy:     # a planned run may have begun meanwhile
            raise busy
        app.restart()
        return {"ok": True}

    @api.get("/config")
    def config():
        return {
            "version": __version__,
            "outdated": newest_code() > STARTED_WITH,       # updated on disk, but this is still the old program
            "can_restart": app.restart is not None,
            "model_host": MODEL_HOST,
            "backends": [{"name": b.name, "kind": b.kind, "base_url": b.base_url, "has_key": bool(b.api_key),
                          "enabled": b.enabled, "load_timeout": b.load_timeout, "load_context": b.load_context,
                          "hardware": b.hardware, "here": hardware.is_here(b.base_url)}
                         for b in s.backends],
            "profiles": {k: {"label": p["label"], "summary": p["summary"], "counts": counts_for(k),
                             "thinking_budget": p.get("thinking_budget", 8192), "needle_sizes": p["needle_sizes"],
                             "web_max": p.get("web_max", 10), "stretch": p.get("stretch", ""),
                             "builtin": p.get("builtin", False), "modified": p.get("modified", False)}
                         for k, p in PROFILES.items()},
            "graders": userdata.GRADERS,
            "effort": {"levels": effort.EFFORTS, "labels": effort.LABELS, "budgets": effort.BUDGETS,
                       "defaults": effort.DEFAULT_BUDGETS},
            "limits": {**limits.CURRENT, "defaults": limits.DEFAULTS, "usual_questions": limits.usual_questions()},
            "custom_problems": app.custom_problems,
            "benchmarks": [{**b.info(), "n_overrides": len(o["exclude"]) + len(o["edits"])}
                           for b in REGISTRY.values() for o in [userdata.overrides(b.key)]],
            "retired": {k: {"key": k, "name": f"{r.name} (older test)", "category": r.category, "by": r.replaced_by}
                        for k, r in RETIRED.items()},
            "categories": CATEGORIES,
            "use_cases": {k: {"label": v["label"], "weights": use_case_weights(k)} for k, v in USE_CASES.items()},
            "hardware": hardware_info(),
            "paths": {"Settings file (servers, keys, profiles)": str(CONFIG_PATH),
                      "Your benchmarks and edits": str(userdata.CUSTOM_DIR),
                      "Downloaded datasets": str(s.data_dir / "datasets"),
                      "Downloaded languages": str(toolchains.TOOLS_DIR),
                      "Results database": str(s.db_path)},
        }

    @api.get("/languages")
    def languages():
        return toolchains.status()

    @api.put("/hardware")
    def put_hardware(body: dict):
        with answer_with(400, ValueError):
            s.hardware = hardware.clean(body)
        save_settings(s)
        return {"ok": True, "hardware": hardware_info()}

    # ---------------------------------------------------------------- servers
    @api.get("/backends/{name}/status")
    def server_status(name: str, refresh: bool = False):
        why, key = trouble(server(name))
        if why:
            return {"ok": False, "error": why, "key": key, "models": []}
        with make_backend(server(name)) as be:
            try:
                return {"ok": True, "models": [m.to_dict() for m in be.list_models(refresh=refresh)]}
            except (httpx.HTTPError, BackendError, ValueError) as e:
                key = e.what if isinstance(e, KeyProblem) else ""
                return {"ok": False, "error": str(e) or type(e).__name__, "key": key, "models": []}

    @api.get("/backends/{name}/online")
    def server_online(name: str):
        why, _ = trouble(server(name))
        return {"ok": not why, "error": why}

    @api.post("/backends/{name}")
    def set_key(name: str, body: ApiKey):
        server(name).api_key = body.api_key.strip()
        forget_env_key(s, server(name))
        save_settings(s)
        return {"ok": True}

    @api.put("/backends/{name}")
    def put_server(name: ServerName, body: Server):
        """Create or change a server. An empty api_key keeps the saved one, unless the address now leads somewhere else."""
        url = clean_url(body.base_url, body.kind)
        with answer_with(400, ValueError):
            described = None if body.hardware is None else hardware.clean(body.hardware)
        b = next((b for b in s.backends if b.name == name), None)
        if not b:
            b = BackendConfig(name, body.kind, url)
            s.backends.append(b)
            s.from_env.pop(name, None)      # of one with the same name, deleted before
            forget_env_key(s, b)
        moved = httpx.URL(b.base_url).copy_with(path="/") != httpx.URL(url).copy_with(path="/")
        key_removed = bool(moved and b.api_key and not body.api_key)
        if body.api_key or body.clear_key or key_removed:
            b.api_key = "" if body.clear_key else body.api_key.strip()
        b.kind, b.base_url, b.enabled = body.kind, url, body.enabled
        if moved or body.api_key or body.clear_key:
            forget_env_key(s, b)
        b.load_timeout = body.load_timeout
        if body.load_context is not None:
            b.load_context = body.load_context
        if described is not None:
            b.hardware = described
        save_settings(s)
        return {"ok": True, "key_removed": key_removed}

    @api.delete("/backends/{name}")
    def delete_server(name: str):
        if app.runner.busy and app.runner.state.cfg["backend"] == name:
            raise HTTPException(409, "A run is using this server.")
        s.backends[:] = [b for b in s.backends if b.name != name]
        save_settings(s)
        return {"ok": True}

    # ---------------------------------------------------------------- profiles and scoring
    @api.put("/profiles/{key}")
    def put_profile(key: ProfileKey, body: Profile):
        old = PROFILES.get(key, BUILTIN["medium"])
        s.profiles[key] = profile_to_config({
            "label": body.label.strip() or key, "summary": body.summary.strip(),
            "thinking_budget": body.thinking_budget or old["thinking_budget"], "web_max": body.web_max or old["web_max"],
            "needle_sizes": body.needle_sizes or old["needle_sizes"],
            "counts": {k: None if v in (None, "", "all") else v for k, v in body.counts.items()}})
        save_settings(s)
        apply_config(s.profiles)
        return {"ok": True}

    @api.delete("/profiles/{key}")
    def delete_profile(key: str):
        """Deletes your profile, or resets a built-in one to its defaults."""
        s.profiles.pop(key, None)
        save_settings(s)
        apply_config(s.profiles)
        return {"ok": True, "reset": key in BUILTIN}

    @api.put("/effort")
    def put_effort(body: Budgets):
        budgets = {**effort.BUDGETS, **body.model_dump(exclude_none=True)}
        if not budgets["low"] <= budgets["medium"] <= budgets["high"]:
            raise HTTPException(400, "Low must not be more than Medium, and Medium not more than High.")
        s.effort = {k: v for k, v in budgets.items() if v != effort.DEFAULT_BUDGETS[k]}
        save_settings(s)
        effort.apply_config(s.effort)
        return {"ok": True, "budgets": effort.BUDGETS}

    @api.put("/limits")
    def put_limits(body: dict):
        """What counts as good. {} goes back to the defaults."""
        with answer_with(400, ValueError):
            s.limits = limits.clean(body)
        save_settings(s)
        limits.apply_config(s.limits)
        return {"ok": True}

    @api.get("/model-notes")
    def model_notes():
        """What we've learned about each model's thinking: does it think even at Off, can it think at all."""
        return app.db.model_notes()

    return api


def warm_up(app: App) -> None:
    """Do the slow look-ups once at the start, so Settings and New run open at once."""
    sandbox.remove_leftovers()
    for b in app.settings.backends:
        if b.kind == "unsloth" and b.enabled and b.api_key:      # Studio takes ~30 s to list its models
            try:
                with make_backend(b) as be:
                    be.list_models()
            except (httpx.HTTPError, BackendError, ValueError) as e:
                logger.info("%s isn't available yet: %s", b.name, e)
    toolchains.status()
