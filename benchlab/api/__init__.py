"""The JSON API behind the page, one file per area. Each has a routes(app) function that returns its router."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from fastapi import HTTPException

from ..config import Settings
from ..db import DB
from ..runner import Runner


@dataclass
class App:
    """What the routes share."""
    settings: Settings
    db: DB
    runner: Runner
    custom_problems: list[str]      # the user's own benchmarks that couldn't be read
    restart: Callable[[], None] | None = None       # set by `benchlab serve`, which knows how


@contextmanager
def answer_with(status: int, *errors: type[Exception]) -> Iterator[None]:
    """Turn these errors into an answer the page can show."""
    try:
        yield
    except errors as e:
        raise HTTPException(status, str(e.args[0]) if e.args else type(e).__name__) from e
