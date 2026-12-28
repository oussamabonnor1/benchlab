"""Executes a benchmark run: for each model -> load -> every item -> grade -> store."""
from __future__ import annotations

import dataclasses
import json
import logging
import random
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import (
    benchmarks,  # noqa: F401  (registers the benchmarks)
    datasets_dl,
    hardware,
)
from .backends import Backend, BackendError, GenOptions, make_backend, trouble
from .config import Settings
from .core import REGISTRY, Grade, Item, ModelResponse, RunContext, duration, states_answer, strip_thinking, whole
from .db import DB
from .effort import budget_for, native_request, off_room
from .profiles import PROFILES, resolve_counts
from .sandbox import SandboxError
from .userdata import get_items

logger = logging.getLogger(__name__)
GIVE_UP_AFTER = 15      # errors in a row before a model is given up on
# A question too long for how the model was loaded says nothing about the next one, so it isn't counted for that
TOO_LONG = re.compile(r"context (?:size|length|window)|maximum context|n_ctx|prompt is too long", re.I)

# Typical output tokens per item with thinking OFF, used for time estimates before we have data.
TYPICAL_TOKENS = {"calendar": 400, "date_math": 540, "arithmetic": 630, "gsm_plus": 330, "web_of_lies": 1300,
                  "zebra": 1400, "text_ops": 80, "ifeval": 400, "json_extract": 170, "bfcl": 60,
                  "ruler": 120, "faitheval": 120, "code_elixir": 300, "code_rust": 350, "code_go": 350, "code_js": 250,
                  "mmstar": 200, "countbench": 60, "threejs": 2500, "trivia": 6, "code_tasks": 400, "humaneval": 300,
                  "mbpp": 250, "math500": 900, "gsm8k": 300, "bbh": 350, "mmlu_pro": 450, "arc": 200,
                  "truthfulqa": 200}


class RunConfig(BaseModel):
    """What to run. Stored with the run, so it can be resumed or repeated."""
    model_config = ConfigDict(extra="ignore")
    backend: str
    models: list[str] = Field(min_length=1)
    profile: str
    thinking: Literal["off", "low", "medium", "high", "on", "default"] = "off"     # "on" is from older runs
    seed: int | None = None                                # None: new questions, the same ones for every model in the run
    concurrency: int = Field(default=1, ge=1, le=16)
    benchmarks: list[str] | None = None                    # None: all in the profile
    overrides: dict[str, int | None] = Field(default_factory=dict)
    temperature: float = Field(default=0.0, ge=0, le=2)
    release_after: bool = True
    note: str = ""

    @field_validator("models")
    @classmethod
    def once_each(cls, models: list[str]) -> list[str]:
        return list(dict.fromkeys(models))


def _whole(resp: ModelResponse) -> ModelResponse:
    """Text that can be saved and shown, whatever the model wrote."""
    resp.content, resp.reasoning, resp.error = whole(resp.content), whole(resp.reasoning), whole(resp.error)
    try:
        resp.tool_calls = json.loads(whole(json.dumps(resp.tool_calls, ensure_ascii=False)))
    except RecursionError:
        unread = {"__raw__": "(nested too deeply to read)"}
        resp.tool_calls = [{"name": whole(c["name"]), "arguments": unread} for c in resp.tool_calls]
    return resp


def _tidy(resp: ModelResponse) -> ModelResponse:
    """For grading: long stretches of nothing are cut short. Searching through them can take minutes, and all else then waits."""
    def shorter(blank: re.Match) -> str:
        lines = blank[0].split("\n")
        return "\n" * min(len(lines) - 1, 500) + lines[-1][:500]
    return dataclasses.replace(resp, content=re.sub(r"\s{1000,}", shorter, resp.content),
                               reasoning=re.sub(r"\s{1000,}", shorter, resp.reasoning))


def _no_final_line(it: Item, resp: ModelResponse) -> bool:
    """Ran out of room while working it out in the answer itself, before the final "ANSWER: ..." line it was asked for."""
    asked = str(it.messages[-1]["content"])
    return resp.finish_reason == "length" and bool(re.search(r"final line\b.*ANSWER:", asked, re.S)) \
        and not states_answer(strip_thinking(resp.content))


def _force_answer(backend, model: str, it: Item, first: ModelResponse, opts: GenOptions) -> ModelResponse:
    tail = (strip_thinking(first.content) or first.reasoning)[-6000:]
    msgs = [
        *it.messages,
        {"role": "assistant", "content": f"(My reasoning so far, cut off because I ran out of thinking budget:)\n...{tail}"},
        {"role": "user", "content": "You have run out of thinking time. Based on your reasoning so far, give your final "
                                    "answer now, in exactly the format the original question asked for. No more reasoning."}]
    follow = Item(id=it.id, messages=msgs, expected=it.expected, meta=it.meta, max_tokens=it.max_tokens,
                  images=it.images, tools=it.tools, context_tokens=it.context_tokens + len(tail) // 3)
    second = backend.chat(model, follow, GenOptions(thinking="off", temperature=opts.temperature, seed=opts.seed,
                                                    off_room=opts.off_room, native=opts.native_off))
    # account for both calls: the user waits for both
    second.reasoning = first.reasoning
    second.prompt_tokens += first.prompt_tokens
    second.completion_tokens += first.completion_tokens
    second.total_time += first.total_time
    second.ttft = first.ttft
    return second


class RunState:
    """Live progress of the active run (polled by the web UI)."""

    def __init__(self, run_id: int, cfg: dict, total: int, before: float = 0.0):
        self.run_id = run_id
        self.before = before      # seconds it had already been going before this resume
        self.cfg = cfg
        self.total = total
        self.done = 0
        self.model = ""
        self.bench = ""
        self.phase = "starting"
        self.started = time.time()
        self.model_started = time.time()
        self.model_done = 0
        self.model_index = 0      # 1-based position of the current model in the run
        self.model_items = 0      # questions for the current model (whole run, incl. ones done before a resume)
        self.model_left = 0       # questions the current model still had to answer when it started this session
        self.answer_secs = 0.0    # answering time of models finished in this session (no load time)
        self.answered = 0         # answers given in this session (a resume starts again at 0)
        self.load_secs: list[float] = []
        self.correct = 0.0
        self.graded = 0                 # answers with a score: failed requests have none
        self.log: deque[str] = deque(maxlen=300)
        self.backend: Backend | None = None     # the model server, while the run goes on
        self.save_log = None      # set by the runner: also keeps each line in the database
        self.stop = threading.Event()      # set by Pause: finish the question in progress, then stop
        self.ended = 0.0
        self.finished = False

    def add_log(self, msg: str):
        line = f"{time.strftime('%H:%M:%S')}  {msg}"
        self.log.append(line)
        if self.save_log:
            try:
                self.save_log(line)
            except Exception:
                logger.exception("Couldn't save a log line")

    def elapsed(self) -> float:
        """Seconds it has been going, all sessions together. Pauses don't count."""
        return self.before + (self.ended or time.time()) - self.started

    def to_dict(self) -> dict:
        now = self.ended or time.time()
        # ETA = seconds per answer so far x answers left, plus a model load for each model still to come.
        # The current model's own pace is used for its remaining questions once it has a few answers.
        eta = None
        remaining = self.total - self.done
        cur_secs = (now - self.model_started) if self.phase == "running" else 0.0
        n = self.answered
        if remaining > 0 and n >= 3:
            overall = (self.answer_secs + cur_secs) / n
            cur_left = max(0, self.model_left - self.model_done)
            if self.model_done >= 3:
                eta = cur_secs / self.model_done * cur_left + overall * max(0, remaining - cur_left)
            else:
                eta = overall * remaining
            models_after = max(0, len(self.cfg["models"]) - self.model_index)
            if self.load_secs:
                eta += sum(self.load_secs) / len(self.load_secs) * models_after
        return {"paused": self.stop.is_set(), "run_id": self.run_id, "total": self.total, "done": self.done, "model": self.model,
                "bench": self.bench, "phase": self.phase, "elapsed": self.elapsed(), "eta": eta,
                "model_index": self.model_index, "model_count": len(self.cfg["models"]),
                "model_done": self.model_done + (self.model_items - self.model_left), "model_items": self.model_items,
                "running_score": (self.correct / self.graded) if self.graded else None,
                "log": list(self.log)[-80:], "finished": self.finished, "seed": self.cfg["seed"],
                "models": self.cfg["models"], "profile": self.cfg["profile"], "thinking": self.cfg["thinking"],
                "backend": self.cfg["backend"]}


def shots_dir(db_path: Path, run_id: int) -> Path:
    """Where a run's files (screenshots and pages of the 3D tasks) live: next to the results database."""
    return Path(db_path).parent / "shots" / str(int(run_id))


def shot_path(db_path: Path, run_id: int, model: str, bench: str, item_id: str, ext: str) -> Path:
    safe = lambda name: re.sub(r"[^\w.-]+", "_", name).lstrip(".") or "_"  # noqa: E731
    return shots_dir(db_path, run_id) / safe(model) / f"{safe(bench)}--{safe(item_id)}.{ext}"


class Runner:
    def __init__(self, settings: Settings, db: DB):
        self.settings = settings
        self.db = db
        self.state: RunState | None = None
        self._thread: threading.Thread | None = None
        self._starting = threading.Lock()

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------
    def plan(self, cfg: RunConfig) -> dict:
        """What a run would do (item counts, rough time) without running it. ValueError if it can't be run."""
        if cfg.profile not in PROFILES:
            raise ValueError(f"There is no profile {cfg.profile!r} (any more).")
        budget = budget_for(cfg.thinking, PROFILES[cfg.profile].get("thinking_budget", 8192))
        rows, total_tokens = [], 0
        for key, n in resolve_counts(cfg.profile, cfg.benchmarks, cfg.overrides).items():
            b = REGISTRY[key]
            n = min((x for x in (n, b.max_items) if x is not None), default=0)
            rows.append({"key": key, "name": b.name, "category": b.category, "n": n, "source": b.source})
            total_tokens += n * (TYPICAL_TOKENS.get(key, 150) + min(budget, 1500))
        return {"benchmarks": rows, "items_per_model": sum(r["n"] for r in rows), "est_output_tokens_per_model": total_tokens}

    def start(self, cfg: RunConfig, resume_run: int | None = None) -> int:
        """Start in the background and return the run's number. RuntimeError when busy, ValueError when it can't be run."""
        with self._starting:
            if self.busy:
                raise RuntimeError("A run is already in progress.")
            cfg = cfg.model_copy(update={"seed": random.randint(1, 999_999) if cfg.seed is None else cfg.seed})
            try:
                self.settings.backend(cfg.backend)
            except KeyError:
                raise ValueError(f"There is no server {cfg.backend!r} (any more). Add it in Settings.") from None
            plan = self.plan(cfg)
            if not plan["items_per_model"]:
                raise ValueError("There is nothing to run: pick at least one benchmark.")
            if resume_run:
                self.db.mark_stale_runs()
                if self.db.run(resume_run)["status"] == "running":
                    raise RuntimeError("Another Bench Lab is busy with this run.")
            if why := trouble(self.settings.backend(cfg.backend))[0]:      # every question would fail
                raise ValueError(why)
            before = 0.0
            if resume_run:
                run_id = resume_run
                before = self.db.run(run_id)["elapsed"]
                self.db.set_run_status(run_id, "running")
            else:
                computer = hardware.of_server(self.settings.backend(cfg.backend), self.settings.hardware)
                run_id = self.db.create_run(cfg.model_dump(), computer)
            st = self.state = RunState(run_id, cfg.model_dump(), plan["items_per_model"] * len(cfg.models), before)
            st.save_log = lambda line: self.db.add_log(run_id, line)
            st.add_log(f"Run #{run_id} {'resumed' if resume_run else 'started'} · seed {cfg.seed}")
            self._thread = threading.Thread(target=self._run, args=(run_id, cfg, st), daemon=True)
            self._thread.start()
            return run_id

    def pause(self):
        """Stop after the question in progress; answers are kept and the run can be resumed later."""
        if self.state and not self.state.finished:
            self.state.stop.set()
            self.state.add_log("Pausing after the current question... (answers so far are saved)")

    def live(self, have: str = "") -> dict:
        """How the model and the computer are doing right now."""
        backend = self.state.backend if self.state else None
        return backend.live(have) if backend else {}

    def notice_dead_runs(self):
        """Runs of a program that was killed, in this program or another, can be resumed from here on."""
        with self._starting:
            self.db.mark_stale_runs(ours=self.state.run_id if self.busy else None)

    def wait(self):
        if self._thread:
            self._thread.join()

    # ------------------------------------------------------------------
    def _run(self, run_id: int, cfg: RunConfig, st: RunState):
        status = "failed"
        try:
            ctx = RunContext(data_dir=self.settings.data_dir, profile=dict(PROFILES[cfg.profile]), thinking=cfg.thinking,
                             log=st.add_log)
            opts = GenOptions(thinking=cfg.thinking, off_room=off_room(), temperature=cfg.temperature, seed=cfg.seed,
                              thinking_budget=budget_for(cfg.thinking, ctx.profile.get("thinking_budget", 8192)))
            st.phase = "preparing benchmarks"
            datasets_dl.stop.set(st.stop)
            work = self._questions(cfg, ctx, st)      # built once: every model gets exactly the same questions
            st.total = len(work) * len(cfg.models)
            if not st.stop.is_set():
                st.add_log(f"{len(work)} items per model × {len(cfg.models)} model(s)")
                if not work:
                    raise ValueError("none of the benchmarks could be prepared")
            ended = []
            with make_backend(self.settings.backend(cfg.backend)) as backend:
                st.backend = backend
                for model in cfg.models:
                    if st.stop.is_set():
                        break
                    try:
                        ended.append(self._run_model(run_id, cfg, backend, model, work, opts, ctx, st))
                    except Exception as e:
                        logger.exception("Run %s: %s failed", run_id, model)
                        st.add_log(f"✗ {model}: stopped by an unexpected problem: {type(e).__name__}: {e}")
                        self.db.set_model_status(run_id, model, "failed", {"error": f"{type(e).__name__}: {e}"})
                        ended.append("failed")
            status = "paused" if st.stop.is_set() else "failed" if set(ended) == {"failed"} else "done"
        except Exception as e:
            logger.exception("Run %s failed", run_id)
            st.add_log(f"Run failed: {e}")
        finally:
            st.ended = time.time()
            self.db.set_run_status(run_id, status, st.elapsed())
            st.add_log(f"Run {status}.")
            st.phase = "finished"
            st.finished = True
            st.backend = None

    def _questions(self, cfg: RunConfig, ctx: RunContext, st: RunState) -> list:
        work = []
        for key, n in resolve_counts(cfg.profile, cfg.benchmarks, cfg.overrides).items():
            b = REGISTRY[key]
            if st.stop.is_set():
                break
            try:
                b.ensure_data(ctx)
                # long questions after short ones: Ollama loads the model again each time the length it needs changes
                work.extend((b, it) for it in sorted(get_items(b, n, cfg.seed, ctx), key=lambda it: it.context_tokens // 4096))
            except Exception as e:
                if st.stop.is_set():        # its download was cut off; resuming starts that again
                    break
                logger.info("%s could not be prepared", key, exc_info=True)
                st.add_log(f"⚠ {b.name}: could not prepare ({e}); skipping")
        return work

    def _save_files(self, run_id: int, model: str, bench: str, item_id: str, files: dict) -> None:
        for ext, data in files.items():
            p = shot_path(self.settings.db_path, run_id, model, bench, item_id, ext)
            p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            p.write_bytes(data)

    def _load(self, backend: Backend, model: str, work: list, opts: GenOptions, st: RunState) -> tuple[dict, GenOptions]:
        """Load the model. Returns what we learned about it, and the options matched to its own thinking controls."""
        # the biggest question, room to answer, and any thinking beyond what Off already allows for
        biggest = max(4096, max((it.context_tokens for _, it in work), default=0))
        info = backend.prepare(model, log=st.add_log, cancel=st.stop,
                               context=biggest + 4096 + max(0, opts.thinking_budget - opts.off_room))
        st.add_log(f"{model}: ready (load {info.get('load_seconds')}s)")
        if info.get("load_seconds") is not None:
            st.load_secs.append(float(info["load_seconds"]))
        caps = backend.reasoning_caps(model)
        native, note = native_request(opts.thinking, caps)
        info["reasoning"] = {"caps": caps, "request": native, "note": note}
        if note:
            st.add_log(f"{model}: thinking {opts.thinking} - {note}")
        return info, dataclasses.replace(opts, native=native, native_off=native_request("off", caps)[0])

    def _run_model(self, run_id: int, cfg: RunConfig, backend: Backend, model: str, work: list, opts: GenOptions,
                   ctx: RunContext, st: RunState) -> str:
        """Ask one model everything it hasn't answered yet. Returns how it ended: done, paused or failed."""
        st.model, st.model_index = model, cfg.models.index(model) + 1
        st.model_started, st.model_done = time.time(), 0
        scores = [r["score"] for r in self.db.results(run_id, model) if not r["error"]]       # those of before a pause count too
        st.graded, st.correct = len(scores), sum(scores)
        done = self.db.done_items(run_id, model)
        known = next((m["info"] for m in self.db.run(run_id)["models"] if m["model"] == model), {})

        def left_to_do() -> list:
            """Leaves out the questions a model has no way of answering: they don't count against it."""
            mine = [(b, it) for b, it in work if not (known.get("vision") is False and b.needs_vision)
                    and not (known.get("tools") is False and b.needs_tools)]
            todo = [(b, it) for b, it in mine if (b.key, it.id) not in done]
            st.total += len(mine) - st.model_items
            st.done += len(mine) - len(todo) - (st.model_items - st.model_left)
            st.model_items, st.model_left = len(mine), len(todo)
            return todo

        st.model_items = st.model_left = len(work)
        todo = left_to_do()
        if not todo:
            st.add_log(f"{model}: already complete")
            self.db.set_model_status(run_id, model, "done")
            return "done"
        self.db.set_model_status(run_id, model, "running")
        st.phase = f"loading {model}"
        try:
            info, opts = self._load(backend, model, work, opts, st)
            for skill, needed, can, what in (
                    ("vision", any(b.needs_vision for b, _ in todo), backend.can_see, "read pictures"),
                    ("tools", any(b.needs_tools for b, _ in todo), backend.can_use_tools, "use tools")):
                if needed:
                    st.phase = f"checking that it can {what}"
                    known[skill] = info[skill] = can(model)
                    if not info[skill]:
                        before, todo = len(todo), left_to_do()
                        st.add_log(f"{model}: can't {what}, so it skips those {before - len(todo)} questions (no score for them)")
                    self.db.set_model_status(run_id, model, "running", {skill: info[skill]})
        except (BackendError, httpx.HTTPError) as e:
            status = "paused" if st.stop.is_set() else "failed"
            st.add_log(f"✗ {model}: {'load cancelled' if status == 'paused' else f'failed to load: {e}'}")
            self.db.set_model_status(run_id, model, status, {"error": str(e)})
            st.done += len(todo)
            return status

        st.phase = "running"
        st.model_started = time.time()  # ETA from answering speed, not load time
        with hardware.GpuSampler(hardware.is_here(backend.cfg.base_url)) as gpu:
            def save_energy():       # now and then, or a run that is killed would forget what it used
                if (wh := gpu.summary().get("gpu_energy_wh")) is not None:
                    total = round(wh + (known.get("gpu_energy_wh") or 0), 2)
                    self.db.set_model_status(run_id, model, "running", {"gpu_energy_wh": total})

            gave_up = self._answer_all(run_id, cfg, backend, model, todo, opts, ctx, st, save_energy)
        seconds = time.time() - st.model_started
        st.answer_secs += seconds
        result = {"bench_seconds": round(seconds, 1), **gpu.summary(), **info, **backend.memory_info(model),
                  "error": f"gave up after {GIVE_UP_AFTER} errors in a row" if gave_up else ""}
        for k in ("bench_seconds", "gpu_energy_wh"):   # a resumed run adds to what it had already used
            if result.get(k) is not None and known.get(k):
                result[k] = round(result[k] + known[k], 1)
        answers = [r["thought"] for r in self.db.results(run_id, model) if not r["error"]]      # also those of before a pause
        share = sum(answers) / len(answers) if answers else None
        if answers:
            result["answers_with_thinking"] = round(share, 3)
            if opts.thinking == "off" and share > 0.5:
                st.add_log(f"⚠ {model}: thought in {sum(answers)}/{len(answers)} answers although thinking was Off")
        self.db.save_model_note(cfg.backend, model, info["reasoning"]["caps"], share if opts.thinking == "off" else None)
        status = "failed" if gave_up else "paused" if st.stop.is_set() else "done"
        self.db.set_model_status(run_id, model, status, result)
        st.add_log(f"{model}: {status} in {duration(seconds)}")
        if status == "paused" or (cfg.release_after and len(cfg.models) > 1):
            backend.release(model)
        return status

    def _answer(self, backend: Backend, model: str, b, it: Item, opts: GenOptions,
                ctx: RunContext) -> tuple[ModelResponse, Grade]:
        resp = _whole(backend.chat(model, it, opts))
        said = strip_thinking(resp.content)
        forced = not resp.error and not resp.tool_calls and (_no_final_line(it, resp) if said else bool(resp.reasoning))
        if forced:
            # Ran out of room while thinking (at any level, including Off for models that think anyway).
            # "Budget forcing" (Muennighoff et al. 2025, s1): hand back the reasoning so far and ask for the
            # final answer straight away.
            resp = _whole(_force_answer(backend, model, it, resp, opts))
        if not resp.error:
            try:
                g = b.grade(it, _tidy(resp), ctx)
            except SandboxError as e:     # nothing the model did: counts as a failed request, so a resumed run asks again
                resp.error = f"the code couldn't be run: {e}"
            except Exception as e:
                logger.exception("Grading %s/%s", b.key, it.id)
                g = Grade(0.0, f"grader error: {type(e).__name__}: {e}")
        if resp.error:
            g = Grade(0.0, f"error: {resp.error[:300]}")
        if forced:
            g.detail = f"[{'room' if said else 'thinking budget'} ran out - answer forced] " + g.detail
            resp.content = f"{said}\n\n[Out of room: asked for the final answer]\n\n{resp.content}" if said else resp.content
        g.detail, g.extracted = whole(g.detail), whole(g.extracted)
        return resp, g

    def _answer_all(self, run_id: int, cfg: RunConfig, backend: Backend, model: str, todo: list, opts: GenOptions,
                    ctx: RunContext, st: RunState, every_ten: Callable[[], None]) -> bool:
        """Whether we gave up on the model."""
        errors_in_a_row = 0
        pool = ThreadPoolExecutor(max_workers=cfg.concurrency)

        def one(b, it):
            return None if st.stop.is_set() else (b, it, *self._answer(backend, model, b, it, opts, ctx))

        try:
            for fut in as_completed([pool.submit(one, b, it) for b, it in todo]):
                if fut.result() is None:
                    continue
                b, it, resp, g = fut.result()
                self.db.save_result(run_id, model, b.key, it, resp, g)
                self._save_files(run_id, model, b.key, it.id, g.files)
                st.done += 1
                st.model_done += 1
                st.answered += 1
                st.graded += not resp.error
                st.correct += g.score
                st.bench = b.name
                if resp.error:
                    errors_in_a_row += not TOO_LONG.search(resp.error)
                    st.add_log(f"✗ {b.key}/{it.id}: {resp.error[:160]}")
                    if errors_in_a_row >= GIVE_UP_AFTER:
                        st.add_log(f"✗ {model}: {GIVE_UP_AFTER} errors in a row - giving up on this model")
                        st.done += len(todo) - st.model_done
                        return True
                else:
                    errors_in_a_row = 0
                if st.model_done % 10 == 0:
                    every_ten()
                    st.add_log(f"{model}: {st.model_done}/{len(todo)} · avg score "
                               f"{st.correct / max(1, st.graded):.0%} · last: {b.key}")
            return False
        finally:
            pool.shutdown(cancel_futures=True)
