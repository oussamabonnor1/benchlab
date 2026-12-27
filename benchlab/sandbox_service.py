"""The service inside the sandbox container (`benchlab sandbox`): runs what it is given and says how it went.

The container has no network, no settings, no results and a read-only disk (see compose.yaml). The app reaches it through
a socket file in a folder that only the two of them share.
"""
from __future__ import annotations

from typing import Literal

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import sandbox, threejs


class Program(BaseModel):
    lang: Literal["python", "js", "go", "rs", "elixir"]
    program: str
    timeout: float = Field(gt=0, le=300)


class Page(BaseModel):
    page: str
    steps: list


def create_service() -> FastAPI:
    sandbox.become_service()
    app = FastAPI(title="Bench Lab sandbox", docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(sandbox.SandboxError)
    async def explain(_: Request, e: sandbox.SandboxError):
        return JSONResponse({"detail": str(e)}, 503)

    @app.post("/run")
    def run(p: Program):
        ok, output = sandbox.run_tests(p.lang, p.program, p.timeout)
        return {"ok": ok, "output": output}

    @app.post("/page")
    def page(p: Page):
        with sandbox.workspace() as (folder, user):
            return threejs.check(p.page, p.steps, user, folder)

    return app


def serve(socket: str) -> None:
    uvicorn.run(create_service(), uds=socket, log_level="warning")
