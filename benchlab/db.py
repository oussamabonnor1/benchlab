"""SQLite storage for runs and per-item results (thread-safe, one connection per call)."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import zlib
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created REAL NOT NULL,
    finished REAL,
    status TEXT NOT NULL,              -- running | done | paused | interrupted | failed
    profile TEXT NOT NULL,
    backend TEXT NOT NULL,
    thinking TEXT NOT NULL,
    seed INTEGER NOT NULL,
    config TEXT NOT NULL,              -- json
    note TEXT DEFAULT '',
    hardware TEXT DEFAULT '{}',        -- json: the computer it ran on (hardware.py)
    pid INTEGER,                       -- the program running it, to tell a live run from one that was cut off
    elapsed REAL                       -- seconds it had been going when it last stopped, pauses not counted
);
CREATE TABLE IF NOT EXISTS run_models (
    run_id INTEGER NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,              -- pending | running | done | failed | paused | interrupted
    started REAL, finished REAL,
    info TEXT DEFAULT '{}',            -- json: load time, memory, gpu stats, error
    PRIMARY KEY (run_id, model)
);
CREATE TABLE IF NOT EXISTS results (
    run_id INTEGER NOT NULL,
    model TEXT NOT NULL,
    bench TEXT NOT NULL,
    item_id TEXT NOT NULL,
    score REAL NOT NULL,
    detail TEXT, extracted TEXT,
    prompt TEXT, response TEXT, reasoning TEXT, tool_calls TEXT,
    prompt_tokens INTEGER, completion_tokens INTEGER,
    ttft REAL, total_time REAL, error TEXT,
    created REAL NOT NULL,
    qhash INTEGER,                     -- fingerprint of the question: the same id can be another question
    PRIMARY KEY (run_id, model, bench, item_id)
);
CREATE INDEX IF NOT EXISTS results_model ON results(model, bench);
CREATE TABLE IF NOT EXISTS hidden (          -- leaderboard rows the user hid (results are kept)
    backend TEXT NOT NULL, model TEXT NOT NULL, thinking TEXT NOT NULL,
    PRIMARY KEY (backend, model, thinking)
);
CREATE TABLE IF NOT EXISTS schedule (        -- runs planned for later; the server starts them when due
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,                        -- when to start (unix time)
    repeat TEXT NOT NULL DEFAULT '',         -- '' | daily | weekly
    config TEXT NOT NULL,                    -- json, the same as a New run
    status TEXT NOT NULL DEFAULT 'waiting',  -- waiting | started | cancelled | failed
    run_id INTEGER, message TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS run_log (         -- the run's log, kept so its page can show it afterwards
    run_id INTEGER NOT NULL, at REAL NOT NULL, line TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS run_log_run ON run_log(run_id);
CREATE TABLE IF NOT EXISTS model_notes (     -- what we've learned about a model's thinking (kept across history wipes)
    backend TEXT NOT NULL, model TEXT NOT NULL,
    caps TEXT,                               -- json: how the server says its thinking is controlled
    off_thinking REAL,                       -- share of answers with thinking when run at Off
    updated REAL NOT NULL,
    PRIMARY KEY (backend, model)
);
"""


VERSION = 2     # goes up with every change to SCHEMA; _upgrade brings older files along


def question_hash(prompt: str | None) -> int:
    return zlib.crc32((prompt or "").encode())


def _upgrade(c: sqlite3.Connection) -> None:
    """Bring a results file from an earlier version up to date."""
    have = lambda table: {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}  # noqa: E731
    for table, column, kind in (("runs", "hardware", "TEXT DEFAULT '{}'"), ("runs", "pid", "INTEGER"),
                                ("runs", "elapsed", "REAL"), ("results", "qhash", "INTEGER")):
        if column not in have(table):
            c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    c.create_function("qhash", 1, question_hash, deterministic=True)
    c.execute("UPDATE results SET qhash = qhash(prompt) WHERE qhash IS NULL")
    # stopped on purpose and can be resumed: that is what "paused" means now
    c.execute("UPDATE runs SET status='paused' WHERE status='cancelled'")
    c.execute("UPDATE run_models SET status='paused' WHERE status='cancelled'")


def _alive(pid: int | None) -> bool:
    if not pid or pid == os.getpid():      # our own number, before we started anything: left over from an earlier program
        return False
    try:       # the number may belong to another program by now
        return b"benchlab" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False


def time_taken(info: dict, config: dict, seconds: float | None) -> float:
    """Seconds a model spent on its answers, without loading it. seconds: those of its answers added up,
    for a run that was cut off before it noted the time."""
    return max(info.get("bench_seconds") or 0, (seconds or 0) / config.get("concurrency", 1))


class DB:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        path.touch()
        path.chmod(0o600)       # other accounts on this computer have no business with your answers
        with self.conn() as c:
            c.executescript(SCHEMA)
            version = c.execute("PRAGMA user_version").fetchone()[0]
            if version > VERSION:
                raise RuntimeError(f"{path} was written by a newer Bench Lab. Update Bench Lab to open it.")
            if version < VERSION:
                _upgrade(c)
                c.execute(f"PRAGMA user_version = {VERSION}")

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # -- what we know about each model's thinking -------------------------------
    def save_model_note(self, backend: str, model: str, caps: dict | None = None, off_thinking: float | None = None):
        with self._lock, self.conn() as c:
            old = c.execute("SELECT caps, off_thinking FROM model_notes WHERE backend=? AND model=?", (backend, model)).fetchone()
            caps_j = json.dumps(caps) if caps else (old["caps"] if old else None)
            off = off_thinking if off_thinking is not None else (old["off_thinking"] if old else None)
            c.execute("INSERT OR REPLACE INTO model_notes(backend, model, caps, off_thinking, updated) VALUES (?,?,?,?,?)",
                      (backend, model, caps_j, off, time.time()))

    def model_notes(self) -> list[dict]:
        """Per model: thinks_at_off (it thinks even when told not to), no_thinking (it can't think), native levels."""
        with self.conn() as c:
            rows = c.execute("SELECT * FROM model_notes ORDER BY model").fetchall()
        out = []
        for r in rows:
            caps = json.loads(r["caps"]) if r["caps"] else {}
            style, always = caps.get("reasoning_style"), bool(caps.get("reasoning_always_on"))
            off = r["off_thinking"]
            why = ("its template always thinks" if always else
                   "it has no off switch, only effort levels" if style == "reasoning_effort" else
                   f"it thought in {off:.0%} of its answers at Off" if off is not None and off > 0.5 else "")
            out.append({"backend": r["backend"], "model": r["model"], "caps": caps, "off_thinking": off,
                        "thinks_at_off": bool(why), "why": why,
                        "no_thinking": caps.get("supports_reasoning") is False,
                        "levels": caps.get("reasoning_effort_levels") or
                                  (["low", "medium", "high"] if style == "reasoning_effort" else [])})
        return out

    # -- scheduled runs ---------------------------------------------------------
    def schedule_add(self, at: float, cfg: dict, repeat: str = "") -> int:
        with self._lock, self.conn() as c:
            return c.execute("INSERT INTO schedule(at, repeat, config, created) VALUES (?,?,?,?)",
                             (at, repeat, json.dumps(cfg), time.time())).lastrowid

    def schedule_list(self, include_done: bool = False) -> list[dict]:
        with self.conn() as c:
            q = "SELECT * FROM schedule" + ("" if include_done else " WHERE status='waiting'") + " ORDER BY at"
            return [dict(r) | {"config": json.loads(r["config"])} for r in c.execute(q).fetchall()]

    def schedule_update(self, sid: int, **fields):
        with self._lock, self.conn() as c:
            for k, v in fields.items():
                c.execute(f"UPDATE schedule SET {k}=? WHERE id=?", (v, sid))

    # -- hidden leaderboard rows -----------------------------------------------
    def hidden(self) -> list[tuple]:
        with self.conn() as c:
            return [tuple(r) for r in c.execute("SELECT backend, model, thinking FROM hidden ORDER BY model")]

    def set_hidden(self, backend: str, model: str, thinking: str, hide: bool):
        with self._lock, self.conn() as c:
            if hide:
                c.execute("INSERT OR IGNORE INTO hidden(backend, model, thinking) VALUES (?,?,?)", (backend, model, thinking))
            else:
                c.execute("DELETE FROM hidden WHERE backend=? AND model=? AND thinking=?", (backend, model, thinking))

    # -- runs ----------------------------------------------------------------
    def create_run(self, cfg: dict, hardware: dict | None = None) -> int:
        with self._lock, self.conn() as c:
            cur = c.execute(
                "INSERT INTO runs(created, status, profile, backend, thinking, seed, config, note, hardware, pid) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (time.time(), "running", cfg["profile"], cfg["backend"], cfg["thinking"], cfg["seed"],
                 json.dumps(cfg), cfg.get("note", ""), json.dumps(hardware or {}), os.getpid()))
            run_id = cur.lastrowid
            for m in cfg["models"]:
                c.execute("INSERT INTO run_models(run_id,model,status) VALUES (?,?,?)", (run_id, m, "pending"))
            return run_id

    def set_run_status(self, run_id: int, status: str, elapsed: float | None = None):
        with self._lock, self.conn() as c:
            c.execute("UPDATE runs SET status=?, finished=?, pid=?, elapsed=COALESCE(?, elapsed) WHERE id=?",
                      (status, None if status == "running" else time.time(), os.getpid(), elapsed, run_id))

    def set_model_status(self, run_id: int, model: str, status: str, info: dict | None = None):
        with self._lock, self.conn() as c:
            row = c.execute("SELECT info FROM run_models WHERE run_id=? AND model=?", (run_id, model)).fetchone()
            merged = json.loads(row["info"]) if row and row["info"] else {}
            merged.update(info or {})
            sets = {"status": status, "info": json.dumps(merged)}
            if status == "running":
                sets["started"] = time.time()
            if status in ("done", "failed", "paused", "interrupted"):
                sets["finished"] = time.time()
            c.execute(f"UPDATE run_models SET {', '.join(k + '=?' for k in sets)} WHERE run_id=? AND model=?",
                      (*sets.values(), run_id, model))

    def runs(self, run_id: int | None = None) -> list[dict]:
        """Every run, newest first (or just the one)."""
        only, args = ("", ()) if run_id is None else (" WHERE run_id=?", (run_id,))
        with self.conn() as c:
            rows = c.execute(f"SELECT * FROM runs{only.replace('run_id', 'id')} ORDER BY id DESC", args).fetchall()
            models = c.execute(f"SELECT * FROM run_models{only} ORDER BY model", args).fetchall()
            answers = {(r["run_id"], r["model"]): r for r in c.execute(
                "SELECT run_id, model, COUNT(*) n, SUM(COALESCE(error, '') != '') errors, SUM(total_time) seconds "
                f"FROM results{only} GROUP BY run_id, model", args)}
        out = {r["id"]: {**dict(r), "config": json.loads(r["config"]), "hardware": json.loads(r["hardware"] or "{}"),
                         "models": [], "n_results": 0, "n_errors": 0} for r in rows}
        for (run_id, _), a in answers.items():
            if run_id in out:
                out[run_id]["n_results"] += a["n"]
                out[run_id]["n_errors"] += a["errors"]
        for m in models:
            if m["run_id"] in out:
                out[m["run_id"]]["models"].append({**dict(m), "info": json.loads(m["info"] or "{}")})
        for r in out.values():
            del r["pid"]
            asked = [(m, answers[r["id"], m["model"]]) for m in r["models"] if (r["id"], m["model"]) in answers]
            answering = sum(time_taken(m["info"], r["config"], a["seconds"]) for m, a in asked)
            r["elapsed"] = max(r["elapsed"] or 0, answering)        # a run that was cut off didn't note its time
        return list(out.values())

    def run(self, run_id: int) -> dict | None:
        return next(iter(self.runs(run_id)), None)

    def delete_run(self, run_id: int):
        with self._lock, self.conn() as c:
            for t in ("results", "run_models", "run_log"):
                c.execute(f"DELETE FROM {t} WHERE run_id=?", (run_id,))
            c.execute("DELETE FROM runs WHERE id=?", (run_id,))

    def mark_stale_runs(self, ours: int | None = None):
        """Runs still marked as running although their program is gone become "interrupted", which can be resumed.
        ours: the run in progress in this very program."""
        with self._lock, self.conn() as c:
            gone = [(r["id"],) for r in c.execute("SELECT id, pid FROM runs WHERE status='running'").fetchall()
                    if r["id"] != ours and not _alive(r["pid"])]
            c.executemany("UPDATE run_models SET status='interrupted' WHERE status IN ('running','pending') AND run_id=?", gone)
            c.executemany("UPDATE runs SET status='interrupted' WHERE id=?", gone)

    # -- log -----------------------------------------------------------------
    def add_log(self, run_id: int, line: str):
        with self._lock, self.conn() as c:
            c.execute("INSERT INTO run_log(run_id, at, line) VALUES (?,?,?)", (run_id, time.time(), line))

    def log(self, run_id: int) -> list[str]:
        with self.conn() as c:
            return [r[0] for r in c.execute("SELECT line FROM run_log WHERE run_id=? ORDER BY rowid", (run_id,))]

    # -- results -------------------------------------------------------------
    def done_items(self, run_id: int, model: str) -> set[tuple[str, str]]:
        with self.conn() as c:
            return {(r[0], r[1]) for r in c.execute(
                "SELECT bench, item_id FROM results WHERE run_id=? AND model=? AND (error IS NULL OR error='')",
                (run_id, model))}

    def save_result(self, run_id: int, model: str, bench: str, item, resp, grade):
        prompt = json.dumps(item.messages)[:200_000]
        row = {"run_id": run_id, "model": model, "bench": bench, "item_id": item.id, "score": grade.score,
               "detail": grade.detail, "extracted": grade.extracted, "prompt": prompt, "response": resp.content[:50_000],
               "reasoning": resp.reasoning[:50_000], "tool_calls": json.dumps(resp.tool_calls) if resp.tool_calls else None,
               "prompt_tokens": resp.prompt_tokens, "completion_tokens": resp.completion_tokens, "ttft": resp.ttft,
               "total_time": resp.total_time, "error": resp.error or None, "created": time.time(),
               "qhash": question_hash(prompt)}
        with self._lock, self.conn() as c:
            c.execute(f"INSERT OR REPLACE INTO results({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", (*row.values(),))

    def results(self, run_id: int | None = None, model: str | None = None, bench: str | None = None) -> list[dict]:
        """Answers without their texts. `thought`: did it think; `qhash`: which question it really was."""
        q, args = ("SELECT run_id, model, bench, item_id, score, detail, extracted, prompt_tokens, completion_tokens, ttft, "
                   "total_time, error, created, qhash, length(trim(coalesce(reasoning, ''))) > 0 AS thought "
                   "FROM results WHERE 1=1"), []
        for col, val in (("run_id", run_id), ("model", model), ("bench", bench)):
            if val is not None:
                q += f" AND {col}=?"
                args.append(val)
        with self.conn() as c:
            return [dict(r) for r in c.execute(q + " ORDER BY created", args)]

    def questions(self, run_id: int) -> set[tuple]:
        """Which questions a run asked: (bench, item_id, fingerprint)."""
        with self.conn() as c:
            return {tuple(r) for r in c.execute("SELECT DISTINCT bench, item_id, qhash FROM results WHERE run_id=?", (run_id,))}

    def result(self, run_id: int, model: str, bench: str, item_id: str) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM results WHERE run_id=? AND model=? AND bench=? AND item_id=?",
                          (run_id, model, bench, item_id)).fetchone()
            return dict(r) if r else None

    def answered(self, run_id: int) -> list[tuple]:
        """Every answer of a run in the order it came in: (rowid, model, bench, item_id, score, error?)."""
        with self.conn() as c:
            return [tuple(r) for r in c.execute(
                "SELECT rowid, model, bench, item_id, score, error IS NOT NULL AND error != '' "
                "FROM results WHERE run_id=? ORDER BY rowid", (run_id,))]
