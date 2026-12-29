"""Starting and following runs, their results, the leaderboard and the schedule."""
from __future__ import annotations

import html
import shutil
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from .. import scheduler, threejs
from ..core import REGISTRY
from ..explain import HOW
from ..export import to_html, to_markdown
from ..joined import joined_mosaic, joined_report, joined_run, joined_runs
from ..report import leaderboard
from ..runner import RunConfig, shot_path, shots_dir
from . import App, answer_with


class Later(BaseModel):
    config: RunConfig
    at: float
    repeat: Literal["", "daily", "weekly"] = ""


class Row(BaseModel):
    """One line of the leaderboard."""
    backend: str
    model: str
    thinking: str
    hidden: bool = True


def routes(app: App) -> APIRouter:
    api, db, runner = APIRouter(prefix="/api"), app.db, app.runner

    def find(run_id: int) -> dict:
        run = db.run(run_id)
        if not run:
            raise HTTPException(404, f"There is no run #{run_id}.")
        return run

    def start(cfg: RunConfig, resume_run: int | None = None) -> dict:
        with answer_with(409, RuntimeError), answer_with(400, ValueError):
            return {"run_id": runner.start(cfg, resume_run)}

    # ---------------------------------------------------------------- the run in progress
    @api.post("/plan")
    def plan(cfg: RunConfig):
        with answer_with(400, ValueError):
            return runner.plan(cfg)

    @api.post("/runs")
    def new_run(cfg: RunConfig):
        return start(cfg)

    @api.post("/runs/{run_id}/resume")
    def resume(run_id: int):
        return start(RunConfig(**find(run_id)["config"]), run_id)

    @api.post("/pause")
    def pause():
        runner.pause()
        return {"ok": True}

    @api.get("/state")
    def state():
        return {"busy": runner.busy, "state": runner.state.to_dict() if runner.state else None}

    @api.get("/live")
    def live(have: str = ""):
        return runner.live(have)

    # ---------------------------------------------------------------- past runs
    def whole(run_id: int) -> dict:
        find(run_id)
        return joined_run(db, run_id)

    @api.get("/runs")
    def runs():
        runner.notice_dead_runs()
        return joined_runs(db)

    @api.delete("/runs/{run_id}")
    def delete_run(run_id: int):
        runner.notice_dead_runs()
        if find(run_id)["status"] == "running":
            raise HTTPException(409, "This run is in progress.")
        db.delete_run(run_id)
        shutil.rmtree(shots_dir(app.settings.db_path, run_id), ignore_errors=True)   # its saved screenshots go with it
        return {"ok": True}

    @api.get("/runs/{run_id}/report")
    def report(run_id: int):
        return joined_report(db, whole(run_id))

    @api.get("/runs/{run_id}/log")
    def log(run_id: int):
        return [line for part in whole(run_id)["parts"] for line in db.log(part)]

    @api.get("/runs/{run_id}/mosaic")
    def run_mosaic(run_id: int):
        run = whole(run_id)
        try:
            planned = runner.plan(RunConfig(**run["config"]))["benchmarks"]
        except ValueError:       # its profile is gone: show what was answered
            planned = []
        return joined_mosaic(db, run, planned)

    @api.get("/runs/{run_id}/export")
    def export(run_id: int, format: Literal["html", "md", "pdf"] = "html", download: bool = True):
        """One run as a file: html (self-contained page), md (markdown), or pdf (the HTML page opens and asks to print)."""
        rep = joined_report(db, whole(run_id))
        text = to_markdown(rep) if format == "md" else to_html(rep, print_now=format == "pdf")
        headers = {"Content-Disposition": f'attachment; filename="benchlab-run-{run_id}.{format}"'} \
            if download and format != "pdf" else {}
        return Response(text, media_type=f"text/{'markdown' if format == 'md' else 'html'}; charset=utf-8", headers=headers)

    # ---------------------------------------------------------------- single answers
    def saved(run_id: int, model: str, bench: str, item_id: str, ext: str):
        path = shot_path(app.settings.db_path, run_id, model, bench, item_id, ext)
        return path if path.is_file() else None

    @api.get("/results")
    def results(run_id: int, model: str, bench: str | None = None):
        return db.results(run_id=run_id, model=model, bench=bench)

    @api.get("/result")
    def result(run_id: int, model: str, bench: str, item_id: str):
        r = db.result(run_id, model, bench, item_id)
        if not r:
            raise HTTPException(404, "There is no such answer.")
        b = REGISTRY.get(bench)
        return {**r, "picture": f"/api/picture/{bench}/{item_id}" if hasattr(b, "picture") else None,
                "checks": b.checks(item_id, r["detail"] or "") if b and not r["error"] else [],
                "fields": b.fields(item_id, r["prompt"] or "", r["response"] or "") if b and not r["error"] else [],
                "how_graded": HOW[bench][1] if bench in HOW else "",
                "shot": bool(saved(run_id, model, bench, item_id, "png")),
                "page": bool(saved(run_id, model, bench, item_id, "html"))}

    @api.get("/shot")
    def shot(run_id: int, model: str, bench: str, item_id: str):
        path = saved(run_id, model, bench, item_id, "png")
        if not path:
            raise HTTPException(404, "There is no screenshot.")
        return FileResponse(path)

    @api.get("/page")
    def page(run_id: int, model: str, bench: str, item_id: str, request: Request):
        """A 3D page a model wrote, to try by hand: in a frame, so it can't take you to another website."""
        if not saved(run_id, model, bench, item_id, "html"):
            raise HTTPException(404, "There is no page.")
        inner = html.escape(f"{request.url.path}/content?{request.url.query}")
        return Response(f"""<!DOCTYPE html><html lang="en"><title>{html.escape(item_id)} by {html.escape(model)}</title>
            <style>body{{margin:0}}iframe{{display:block;width:100vw;height:100vh;border:0}}</style>
            <iframe sandbox="allow-scripts allow-pointer-lock" title="The model's page" src="{inner}" autofocus></iframe>""",
                        media_type="text/html; charset=utf-8", headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-src 'self'",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})

    @api.get("/page/content")
    def page_content(run_id: int, model: str, bench: str, item_id: str, request: Request):
        """The page itself. It runs sealed off: its own empty origin, no requests, no forms. Only
        WebRTC gets through: browsers have no way to refuse that to a page."""
        path = saved(run_id, model, bench, item_id, "html")
        if not path:
            raise HTTPException(404, "There is no page.")
        here = str(request.base_url).rstrip("/")
        return Response(path.read_bytes(), media_type="text/html; charset=utf-8", headers={
            "Content-Security-Policy": "sandbox allow-scripts allow-pointer-lock; default-src 'none'; "
                                       f"script-src 'unsafe-inline' 'unsafe-eval' {here}/three/ blob: data:; "
                                       "style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; "
                                       "connect-src data: blob:; worker-src blob:",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})

    # ---------------------------------------------------------------- leaderboard
    @api.get("/leaderboard")
    def ranking():
        return leaderboard(db, {part: r["id"] for r in joined_runs(db) for part in r["parts"]})

    @api.get("/hidden")
    def hidden_rows():
        return [{"backend": b, "model": m, "thinking": t} for b, m, t in db.hidden()]

    @api.put("/hidden")
    def hide_row(row: Row):
        db.set_hidden(row.backend, row.model, row.thinking, row.hidden)
        return {"ok": True}

    # ---------------------------------------------------------------- schedule
    @api.get("/schedule")
    def schedule():
        return db.schedule_list()

    @api.post("/schedule")
    def schedule_run(body: Later):
        if body.at < time.time() - 60:
            raise HTTPException(400, "That time has already passed.")
        with answer_with(400, ValueError):
            runner.plan(body.config)
        return {"id": db.schedule_add(body.at, body.config.model_dump(), body.repeat)}

    @api.post("/schedule/{sid}/start")
    def start_scheduled(sid: int):
        job = next((j for j in db.schedule_list() if j["id"] == sid), None)
        if not job:
            raise HTTPException(404, "This run is no longer scheduled: it has started or was cancelled.")
        with answer_with(409, RuntimeError), answer_with(400, ValueError):
            return {"run_id": scheduler.begin(db, runner, job, time.time())}

    @api.delete("/schedule/{sid}")
    def cancel_scheduled(sid: int):
        db.schedule_update(sid, status="cancelled")
        return {"ok": True}

    return api


def three_routes() -> APIRouter:
    files = APIRouter()

    @files.get("/three/{path:path}")
    def three_file(path: str):
        """three.js for the pages models wrote, from the local copy. They have no origin of their own, hence the "*"."""
        data = threejs.library_file(path)
        if data is None:
            raise HTTPException(404, "This isn't part of three.js.")
        return Response(data, media_type="text/javascript; charset=utf-8",
                        headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=86400"})

    return files
