"""The web app: the JSON API (api/) and the page in static/."""
from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import scheduler, startup
from .api import App, benchmarks, runs, settings
from .config import Settings
from .db import DB
from .runner import Runner

STATIC = Path(__file__).parent / "static"
# The page only uses its own files, so nothing a model or server says could run as a script in it
PAGE_POLICY = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
               "form-action 'self'; frame-ancestors 'self'")


def create_app(s: Settings) -> FastAPI:
    db = DB(s.db_path)
    db.mark_stale_runs()
    shared = App(s, db, Runner(s, db), startup.apply(s))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        stop = threading.Event()
        threading.Thread(target=settings.warm_up, args=(shared,), daemon=True).start()
        threading.Thread(target=scheduler.loop, args=(db, shared.runner, stop), daemon=True).start()
        yield
        stop.set()
        shared.runner.pause()       # so that quitting waits for the question in progress, not for all that are left

    app = FastAPI(title="Bench Lab", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.shared = shared

    @app.middleware("http")
    async def only_our_page(request: Request, call_next):
        """Other websites can make your browser send requests here, but not with a header of their own choosing."""
        if request.method not in ("GET", "HEAD") and "x-benchlab" not in request.headers:
            return JSONResponse({"detail": "Changes must come from Bench Lab's own page (header X-Benchlab: 1)."}, 403)
        # They couldn't read the answers either, but shouldn't make Bench Lab work for them. Following a link is fine.
        elsewhere = request.headers.get("sec-fetch-site") == "cross-site" and request.headers.get("sec-fetch-mode") != "navigate"
        if elsewhere and request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Other websites can't use Bench Lab."}, 403)
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers.setdefault("Content-Security-Policy", PAGE_POLICY)      # it's the same page there
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Cache-Control", "no-cache")     # ask again each time, or an update shows half the old page
        return response

    # Without this, a website could point its own name at this computer and read everything here ("DNS rebinding")
    names = {"localhost", "127.0.0.1", s.host, *s.allowed_hosts} - {"0.0.0.0"}
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=sorted(names), www_redirect=False)

    @app.exception_handler(RequestValidationError)
    async def explain(_: Request, e: RequestValidationError):
        problems = [f"{'.'.join(map(str, p['loc'][1:])) or 'request'}: {p['msg']}" for p in e.errors()]
        return JSONResponse({"detail": "; ".join(problems[:3])}, 400)

    for routes in (settings.routes, benchmarks.routes, runs.routes):
        app.include_router(routes(shared))
    app.include_router(runs.three_routes())
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", headers={"Content-Security-Policy": PAGE_POLICY})

    return app
