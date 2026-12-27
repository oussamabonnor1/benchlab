"""Starts scheduled runs when they are due and nothing else is running. Only while the app is running."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta

from .db import DB
from .runner import RunConfig, Runner

logger = logging.getLogger(__name__)
STEPS = {"daily": timedelta(days=1), "weekly": timedelta(weeks=1)}


def next_time(at: float, repeat: str, now: float) -> float:
    """The next time after `now`, at the same time of day (also when the clocks change in between). A night on which that
    time doesn't exist, because the clocks go forward, is skipped."""
    when = datetime.fromtimestamp(at)
    while when.timestamp() <= now or datetime.fromtimestamp(when.timestamp()) != when:
        when += STEPS[repeat]
    return when.timestamp()


def begin(db: DB, runner: Runner, job: dict, now: float) -> int:
    """Start a scheduled run, on time or early. One that repeats stays planned for its next time."""
    run_id = runner.start(RunConfig(**job["config"]))
    db.schedule_update(job["id"], status="started", run_id=run_id, message="")
    if job["repeat"]:
        db.schedule_add(next_time(job["at"], job["repeat"], now), job["config"], job["repeat"])
    return run_id


def start_due(db: DB, runner: Runner, now: float) -> None:
    due = [job for job in db.schedule_list() if job["at"] <= now]
    for job in due:
        if runner.busy:
            db.schedule_update(job["id"], message="Due - waiting for the current run to finish")
            return
        try:
            begin(db, runner, job, now)
        except ValueError as e:      # e.g. its server isn't on yet. It stays in the list, with why, until it can or is cancelled
            db.schedule_update(job["id"], message=f"Waiting: {str(e)[:300]}")


def loop(db: DB, runner: Runner, stop: threading.Event) -> None:
    while not stop.wait(15):
        try:
            start_due(db, runner, time.time())
        except Exception:
            logger.exception("Scheduled runs")
