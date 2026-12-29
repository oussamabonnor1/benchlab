"""Command line: `benchlab serve | doctor | models | list | download | run | runs | report | sandbox`."""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
from pathlib import Path

import httpx
import uvicorn

from . import __version__, hardware, sandbox, startup, threejs, toolchains
from .backends import BackendError, make_backend
from .config import CONFIG_PATH, load_settings
from .core import REGISTRY, RunContext, duration
from .db import DB
from .effort import EFFORTS
from .export import pct, to_markdown
from .joined import joined_report, joined_run, joined_runs
from .profiles import PROFILES
from .report import USE_CASES, run_report
from .runner import RunConfig, Runner


def cmd_doctor(s, a):
    print(f"Settings file: {CONFIG_PATH} ({'found' if CONFIG_PATH.exists() else 'not there yet - using defaults'})")
    print(f"This computer: {hardware.short(hardware.current(s.hardware))}")
    for b in s.backends:
        print(f"\n[{b.name}] {b.kind} at {b.base_url}, API key {'set' if b.api_key else 'not set'}")
        try:
            with make_backend(b) as be:
                be.ping()
                ms = be.list_models()
            print(f"  ✓ {len(ms)} model(s): " + ", ".join(m.id + (" (loaded)" if m.loaded else "") for m in ms[:20]))
        except (httpx.HTTPError, BackendError, ValueError) as e:
            print(f"  ✗ {e}")
    print(f"\nRunning model-written code safely: {sandbox.problem() or 'yes'}")
    for tool in toolchains.status():
        print(f"  {tool['name']}: " + ("will be downloaded when a run needs it" if tool["state"] == "missing" else
                                      f"{tool['state']} {tool['version']}"))


def cmd_models(s, a):
    for b in s.backends:
        if a.backend and b.name != a.backend:
            continue
        try:
            with make_backend(b) as be:
                for m in be.list_models():
                    print(f"{b.name:10s} {m.id:50s} {m.params:>8s} {m.quant:>8s} {'loaded' if m.loaded else ''}")
        except (httpx.HTTPError, BackendError, ValueError) as e:
            print(f"{b.name}: {e}", file=sys.stderr)


def cmd_list(s, a):
    print("Profiles:")
    for k, p in PROFILES.items():
        print(f"  {k:10s} {p['summary']}")
    print("\nBenchmarks (items per profile: light/medium/thorough/extensive):")
    for k, b in REGISTRY.items():
        c = [PROFILES[p]["counts"].get(k, None if b.source == "custom" else 0) for p in PROFILES]
        cs = "/".join("all" if x is None else str(x) for x in c)
        print(f"  {k:16s} [{b.category:12s}] {b.source:10s} {cs:18s} {b.name}")


def cmd_download(s, a):
    """Everything a run could need, so runs work without internet afterwards."""
    steps = {b.name: b.ensure_data for b in REGISTRY.values()}
    if a.languages:
        steps = {t.name: lambda ctx, k=k: toolchains.ensure(k, ctx.log) for k, t in toolchains.TOOLS.items()}
        steps["three.js"] = lambda ctx: threejs.prepare(ctx.log)
    ctx = RunContext(data_dir=s.data_dir, profile=PROFILES["extensive"], log=lambda msg: print(f"  {msg}"))
    failed = 0
    for name, step in steps.items():
        print(name)
        try:
            step(ctx)
        except (OSError, RuntimeError, ValueError) as e:
            failed += 1
            print(f"  ✗ {e}")
    sys.exit(1 if failed else 0)


def _server_with(s, model: str) -> str:
    """The first server that has the model."""
    for b in s.backends:
        if b.enabled:
            try:
                with make_backend(b) as be:
                    if any(m.id == model for m in be.list_models()):
                        return b.name
            except (httpx.HTTPError, BackendError, ValueError):
                continue
    sys.exit(f"No server has {model!r}. `benchlab models` lists what there is.")


def _finish(runner: Runner) -> None:
    """After Ctrl+C: let the question in progress finish, unless Ctrl+C comes again."""
    if not runner.busy:
        return
    print("\nPausing after the current question (Ctrl+C again to quit immediately)...", flush=True)
    runner.pause()
    try:
        runner.wait()
    except KeyboardInterrupt:
        run_id = runner.state.run_id
        runner.db.set_run_status(run_id, "paused", runner.state.elapsed())
        print(f"\nQuit. Answers so far are saved; continue with `benchlab run --resume {run_id}`.", flush=True)
        os._exit(130)       # an ordinary exit would still wait for the answer


def cmd_run(s, a):
    db = DB(s.db_path)
    runner = Runner(s, db)
    try:
        if a.resume:
            run = db.run(a.resume) or sys.exit(f"No run #{a.resume}")
            cfg = RunConfig(**run["config"])
        else:
            names = lambda text: [name.strip() for name in text.split(",") if name.strip()]  # noqa: E731
            models = names(a.models)
            if not models:
                sys.exit("--models is required (comma separated). See `benchlab models`.")
            if unknown := [k for k in names(a.only or "") if k not in REGISTRY]:
                sys.exit(f"There is no benchmark called {', '.join(unknown)}. There are: {', '.join(REGISTRY)}.")
            cfg = RunConfig(backend=a.backend or _server_with(s, models[0]), models=models, profile=a.profile,
                            thinking=a.thinking, seed=a.seed, concurrency=a.concurrency,
                            benchmarks=names(a.only) if a.only else None, note=a.note or "")
        plan = runner.plan(cfg)
        print(f"Plan: {plan['items_per_model']} items per model, ~{plan['est_output_tokens_per_model']:,} output tokens")
        run_id = runner.start(cfg, resume_run=a.resume)
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))
    print(f"Run #{run_id} started. (Ctrl+C to stop; resume later with `benchlab run --resume {run_id}`)")
    seen = 0 if not a.resume else len(db.log(run_id)) - 1

    def show_news():
        nonlocal seen
        for line in (new := db.log(run_id)[seen:]):
            print(f"\r{line:79s}")
        seen += len(new)

    try:
        while runner.busy:
            time.sleep(1)
            show_news()
            st = runner.state.to_dict()
            print(f"\r  {st['done']}/{st['total']} {st['model'][:30]:30s} {st['bench'][:25]:25s}"
                  f" eta {duration(st['eta'] or 0):8s} ", end="", flush=True)
    except KeyboardInterrupt:
        _finish(runner)
    show_news()
    _print_report(run_report(db, run_id))


def _print_report(rep):
    print()
    cats = [k for k in USE_CASES if any(k in m["use_cases"] for m in rep["models"])]
    hdr = f"{'model':34s} {'ALL':>4s} " + " ".join(f"{k[:7]:>7s}" for k in cats) + "   tok/s"
    print(hdr)
    print("-" * len(hdr))
    for m in rep["models"]:
        tps = m["speed"]["tokens_per_sec"]
        print(f"{m['model'][:34]:34s} {pct(m['overall']):>4s} "
              + " ".join(f"{pct(m['use_cases'].get(k, {}).get('score')):>7s}" for k in cats)
              + (f"   {tps:5.0f}" if tps else ""))
    print("\nColumns: " + ", ".join(f"{k} = {USE_CASES[k]['label']}" for k in cats))


def cmd_report(s, a):
    db = DB(s.db_path)
    rep = joined_report(db, joined_run(db, a.run_id) or sys.exit(f"No run #{a.run_id}"))
    if a.markdown:
        md = to_markdown(rep)
        if a.markdown == "-":
            print(md)
        else:
            Path(a.markdown).write_text(md)
            print(f"Wrote {a.markdown}")
    else:
        _print_report(rep)


def cmd_runs(s, a):
    for r in joined_runs(DB(s.db_path)):
        print(f"#{r['id']:<4d} {time.strftime('%Y-%m-%d %H:%M', time.localtime(r['created']))}  {r['status']:9s} "
              f"{r['profile']:9s} think={r['thinking']:7s} {' + '.join(r['backends']):8s} {r['n_results']:5d} results  "
              + ", ".join(m["model"] for m in r["models"]))


def cmd_serve(s, a):
    from .server import create_app  # only needed here, and it takes a moment to load
    s.host, port = a.host or s.host, a.port or s.port
    print(f"Bench Lab is at http://{'localhost' if s.host in ('127.0.0.1', '0.0.0.0') else s.host}:{port}  (Ctrl+C to stop)",
          flush=True)
    app = create_app(s)
    signal.signal(signal.SIGTERM, lambda *_: None)      # uvicorn stops on it, and sends it on when done: there is more to do
    server = uvicorn.Server(uvicorn.Config(app, host=s.host, port=port, log_level="warning"))
    shared, again = app.state.shared, []

    def restart():
        again.append(True)
        server.should_exit = True

    shared.restart = restart
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    _finish(shared.runner)
    if again:       # the same process, in the same terminal, with the code as it is now
        os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])
    if not server.started:
        sys.exit(3)     # it has said why, such as a port that's taken


def cmd_sandbox(s, a):
    from .sandbox_service import serve
    serve(a.socket)


def main(argv=None):
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="benchlab", description="Benchmark local LLMs.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("serve", help="start the web UI")
    sp.add_argument("--host")
    sp.add_argument("--port", type=int)
    sub.add_parser("doctor", help="check connectivity to the configured servers")
    sp = sub.add_parser("models", help="list models on the servers")
    sp.add_argument("--backend")
    sub.add_parser("list", help="list profiles and benchmarks")
    sp = sub.add_parser("download", help="download the questions now (otherwise done by the first run that needs them)")
    sp.add_argument("--languages", action="store_true", help="download missing languages and the 3D browser instead")
    sp = sub.add_parser("run", help="run benchmarks from the terminal")
    sp.add_argument("--backend", default="", help="which server (default: the first that has the model)")
    sp.add_argument("--models", default="", help="comma-separated model ids")
    sp.add_argument("--profile", default="light", help="light, medium, thorough, extensive, or one of yours")
    sp.add_argument("--thinking", default="off", choices=[*EFFORTS, "default"],
                    help="how much the model may think first")
    sp.add_argument("--only", help="comma-separated benchmark keys to run (default: all in profile)")
    sp.add_argument("--seed", type=int, default=None, help="repeat a set of questions (default: new random ones)")
    sp.add_argument("--concurrency", type=int, default=1)
    sp.add_argument("--note")
    sp.add_argument("--resume", type=int, help="resume an interrupted run id")
    sp = sub.add_parser("report", help="print a run's results")
    sp.add_argument("run_id", type=int)
    sp.add_argument("--markdown", help="write markdown to this file ('-' for stdout)")
    sub.add_parser("runs", help="list past runs")
    sp = sub.add_parser("sandbox", help="(Docker) the service that runs model-written code")
    sp.add_argument("--socket", required=True)
    a = p.parse_args(argv)
    if a.cmd == "sandbox":       # it has no settings, and shouldn't look for any
        return cmd_sandbox(None, a)
    s = load_settings()
    if a.cmd != "serve":
        startup.apply(s)
    {"serve": cmd_serve, "doctor": cmd_doctor, "models": cmd_models, "list": cmd_list, "download": cmd_download,
     "run": cmd_run, "report": cmd_report, "runs": cmd_runs}[a.cmd](s, a)


if __name__ == "__main__":
    main()
