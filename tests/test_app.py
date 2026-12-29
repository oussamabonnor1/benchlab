"""The app from the outside: a pretend model server, runs from start to finish, the API and its protection."""
import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from benchlab import cli, config, limits, scheduler
from benchlab.backends import GenOptions, trouble
from benchlab.benchmarks.established import _BFCL_KINDS, BFCL
from benchlab.config import BackendConfig
from benchlab.core import ANSWER_INSTRUCTION, REGISTRY, Grade, Item, ModelResponse
from benchlab.db import DB
from benchlab.export import to_html, to_markdown
from benchlab.hardware import GpuSampler
from benchlab.joined import joined_mosaic, joined_report, joined_run, joined_runs
from benchlab.report import leaderboard, run_report
from benchlab.runner import GIVE_UP_AFTER, RunConfig, Runner, _tidy, _whole, shot_path
from benchlab.server import create_app


class PretendModel(BaseHTTPRequestHandler):
    status = 200

    def do_GET(self):
        if self.server.key and self.headers["Authorization"] != f"Bearer {self.server.key}":
            self.send_error(401)
            return
        self.reply(json.dumps({"data": [{"id": "good"}, {"id": "other"}]}).encode(), "application/json")

    def do_POST(self):
        model = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.server.broken and "Say OK" not in str(model["messages"]):
            self.send_error(500 if self.server.broken is True else 400, str(self.server.broken))
            return
        if self.server.no_tools and model.get("tools"):
            self.send_error(400, "this model does not support tools")
            return
        time.sleep(self.server.slow)
        self.server.asked.append(model)
        chunk = {"choices": [self.server.says], "usage": {"prompt_tokens": 9, "completion_tokens": 7}}
        self.reply(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode(), "text/event-stream")

    def reply(self, body: bytes, kind: str):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@pytest.fixture
def model_server(settings):
    server = ThreadingHTTPServer(("127.0.0.1", 0), PretendModel)
    server.broken, server.slow, server.asked, server.no_tools, server.key = False, 0, [], False, ""
    server.says = {"delta": {"content": "ANSWER: 42"}}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings.backends[0].base_url = f"http://127.0.0.1:{server.server_port}"
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def client(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "benchlab.toml")
    with TestClient(create_app(settings), base_url="http://localhost:8765", headers={"X-Benchlab": "1"}) as c:
        yield c


CFG = {"backend": "local", "models": ["good"], "profile": "light", "benchmarks": ["arithmetic", "calendar"], "seed": 5}


def wait(client):
    for _ in range(200):
        if not client.get("/api/state").json()["busy"]:
            return
        time.sleep(0.05)
    raise AssertionError("the run didn't end")


def run(client, **changes) -> int:
    r = client.post("/api/runs", json={**CFG, **changes})
    assert r.status_code == 200, r.text
    wait(client)
    return r.json()["run_id"]


# ---------------------------------------------------------------- runs

def test_a_run_from_start_to_finish(client, model_server):
    rid = run(client)
    rep = client.get(f"/api/runs/{rid}/report").json()
    assert rep["run"]["status"] == "done" and rep["run"]["hardware"]["cpu"]
    model = rep["models"][0]
    assert model["speed"]["items"] == 14 and model["speed"]["errors"] == 0
    assert model["speed"]["hardware"] == rep["run"]["hardware"]
    assert model["speed"]["asked"] == 14 and model["speed"]["time_taken"] > 0
    board = client.get("/api/leaderboard").json()
    assert [(r["model"], r["speed"]["hardware"]) for r in board] == [("good", rep["run"]["hardware"])]
    mosaic = client.get(f"/api/runs/{rid}/mosaic").json()
    assert sum(b["n"] for b in mosaic["benches"]) == 14
    for kind in ("html", "md"):
        text = client.get(f"/api/runs/{rid}/export", params={"format": kind}).text
        assert text.count("good") >= 2 and "Computer:" in text and "Day of the week" in text


def test_questions_too_long_for_the_model_do_not_end_its_run(client, model_server):
    """Before, 15 long documents in a row were enough to skip coding, pictures and 3D."""
    model_server.broken = "request (9000 tokens) exceeds the available context size (4096 tokens)"
    rid = run(client, profile="thorough")
    speed = client.get(f"/api/runs/{rid}/report").json()["models"][0]["speed"]
    assert speed["items"] == speed["errors"] > GIVE_UP_AFTER


def test_a_model_that_keeps_failing_is_marked_failed(client, model_server, settings):
    model_server.broken = True
    rid = run(client, profile="thorough")
    rep = client.get(f"/api/runs/{rid}/report").json()
    assert rep["run"]["status"] == rep["models"][0]["status"] == "failed"
    assert rep["models"][0]["speed"]["items"] == GIVE_UP_AFTER
    assert "errors in a row" in rep["models"][0]["info"]["error"]
    model_server.broken = False          # and it can be picked up again
    with DB(settings.db_path).conn() as c:
        assert c.execute("SELECT elapsed FROM runs").fetchone()[0] > 0
        c.execute("UPDATE runs SET elapsed=5000")
    assert client.post(f"/api/runs/{rid}/resume").status_code == 200
    wait(client)
    assert client.get(f"/api/runs/{rid}/report").json()["run"]["status"] == "done"
    assert 5000 < client.get("/api/state").json()["state"]["elapsed"] < 5100        # it went on from where it was
    assert 5000 < client.get("/api/runs").json()[0]["elapsed"] < 5100


def test_an_unexpected_problem_ends_the_run_cleanly(client, model_server, monkeypatch):
    monkeypatch.setattr(DB, "save_result", lambda *_: 1 / 0)
    rid = run(client, models=["good", "other"])
    rep = client.get(f"/api/runs/{rid}/report").json()
    assert rep["run"]["status"] == "failed" and {m["status"] for m in rep["models"]} == {"failed"}


def test_a_key_problem_is_told_apart_from_a_server_that_is_off(client, model_server):
    def status():
        st = client.get("/api/backends/local/status").json()
        return st["ok"], st.get("key"), st.get("error")
    model_server.key = "right"
    assert status() == (False, "missing", "local needs an API key.")
    assert client.post("/api/runs", json=CFG).json()["detail"] == "local needs an API key."
    client.post("/api/backends/local", json={"api_key": "wrong"})
    assert status() == (False, "refused", "local refused the API key.")
    client.post("/api/backends/local", json={"api_key": " right "})
    assert status() == (True, None, None)
    model_server.shutdown()
    model_server.server_close()
    assert status() == (False, "", "local is offline.")


@pytest.mark.parametrize("key, code, what", [("", 200, "missing"), ("k", 401, "refused"), ("k", 403, "limited"), ("k", 200, "")])
def test_what_is_wrong_with_a_studio_key(monkeypatch, key, code, what):
    def get(_, url, **__):
        ok = "/api/health" in url
        return httpx.Response(200 if ok else code, json={}, request=httpx.Request("GET", url))
    monkeypatch.setattr(httpx.Client, "get", get)
    assert trouble(BackendConfig("studio", "unsloth", "http://127.0.0.1:9", api_key=key))[1] == what


def test_nothing_starts_on_a_server_that_is_off(client, model_server):
    rid = run(client)
    assert client.get("/api/backends/local/online").json() == {"ok": True, "error": ""}
    model_server.shutdown()
    model_server.server_close()
    assert client.get("/api/backends/local/online").json() == {"ok": False, "error": "local is offline."}
    assert client.get("/api/backends/local/status").json()["error"] == "local is offline."
    for r in (client.post("/api/runs", json=CFG), client.post(f"/api/runs/{rid}/resume")):
        assert (r.status_code, r.json()["detail"]) == (400, "local is offline.")
    assert [r["status"] for r in client.get("/api/runs").json()] == ["done"]


@pytest.mark.parametrize("wrong", [{"models": []}, {"profile": "gone"}, {"backend": "gone"}, {"benchmarks": ["gone"]},
                                   {"concurrency": 0}, {"seed": "x"}])
def test_impossible_runs_are_refused_without_a_trace(client, wrong):
    r = client.post("/api/runs", json={**CFG, **wrong})
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)
    assert client.get("/api/runs").json() == []


def test_a_file_of_the_version_before_can_be_resumed(client, model_server, settings):
    run_id = run(client, benchmarks=["calendar"])
    db = DB(settings.db_path)
    with db.conn() as c:
        fields = lambda: {r["name"] for r in c.execute("PRAGMA table_info(runs)")}  # noqa: E731
        now = fields()
        # built again rather than DROP COLUMN, which the SQLite of Ubuntu 24.04 can't do after a comment
        made = c.execute("SELECT sql FROM sqlite_master WHERE name='runs'").fetchone()[0]
        before = ", ".join(r["name"] for r in c.execute("PRAGMA table_info(runs)") if r["name"] != "elapsed")
        c.execute(f"CREATE TEMP TABLE kept AS SELECT {before} FROM runs")
        c.execute("DROP TABLE runs")
        c.execute(re.sub(r",([^\n]*)\n *elapsed [^\n]*", r"\1", made))
        assert fields() == now - {"elapsed"}
        c.execute(f"INSERT INTO runs ({before}) SELECT {before} FROM kept")
        c.execute("UPDATE runs SET status='paused'")
        c.execute("PRAGMA user_version = 1")
    DB(settings.db_path)            # as when Bench Lab starts
    with db.conn() as c:
        assert {r["name"] for r in c.execute("PRAGMA table_info(runs)")} == now
    assert client.get("/api/runs").json()[0]["elapsed"] > 0         # it never noted its time: that of its answers
    assert client.post(f"/api/runs/{run_id}/resume").status_code == 200
    wait(client)
    assert client.get("/api/runs").json()[0]["status"] == "done"


def test_old_results_files_are_upgraded(tmp_path):
    import sqlite3
    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as c:
        c.executescript("""
            CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, finished REAL, status TEXT NOT NULL,
              profile TEXT NOT NULL, backend TEXT NOT NULL, thinking TEXT NOT NULL, seed INTEGER NOT NULL, config TEXT NOT NULL,
              note TEXT DEFAULT '');
            CREATE TABLE results (run_id INTEGER NOT NULL, model TEXT NOT NULL, bench TEXT NOT NULL, item_id TEXT NOT NULL,
              score REAL NOT NULL, detail TEXT, extracted TEXT, prompt TEXT, response TEXT, reasoning TEXT, tool_calls TEXT,
              prompt_tokens INTEGER, completion_tokens INTEGER, ttft REAL, total_time REAL, error TEXT, created REAL NOT NULL,
              PRIMARY KEY (run_id, model, bench, item_id));
            INSERT INTO runs VALUES (1, 1.0, 2.0, 'cancelled', 'light', 'local', 'off', 1, '{"models": ["m"]}', '');
            INSERT INTO results(run_id, model, bench, item_id, score, prompt, completion_tokens, total_time, created)
              VALUES (1, 'm', 'needle', 'a', 1, 'hello', 9, 1.0, 1.0);""")
    db = DB(path)
    assert (db.run(1)["status"], db.run(1)["hardware"]) == ("paused", {})
    assert db.results()[0]["qhash"] == 907060870      # crc32 of "hello"
    DB(path)                                          # a second time changes nothing


# ---------------------------------------------------------------- protection

def test_other_names_for_this_computer_are_refused(client):
    assert client.get("/api/config", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/config").status_code == 200


@pytest.mark.parametrize("method, path", [("POST", "/api/pause"), ("POST", "/api/runs"), ("DELETE", "/api/runs/1"),
                                          ("PUT", "/api/backends/local")])
def test_other_websites_cannot_change_anything(client, method, path):
    del client.headers["X-Benchlab"]
    assert client.request(method, path).status_code == 403


def test_other_websites_cannot_make_it_work(client):
    elsewhere = {"Sec-Fetch-Site": "cross-site"}
    assert client.get("/api/runs", headers={**elsewhere, "Sec-Fetch-Mode": "no-cors"}).status_code == 403
    assert client.get("/api/runs", headers={**elsewhere, "Sec-Fetch-Mode": "navigate"}).status_code == 200      # a link
    assert client.get("/api/runs", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200


def test_a_key_loses_the_line_ending_it_was_copied_with(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "benchlab.toml")
    config.CONFIG_PATH.write_text('[backends.a]\nkind = "openai"\nbase_url = "http://a:1"\napi_key = "one \\r\\n"\n'
                                  '[backends.b]\nkind = "openai"\nbase_url = "http://b:1"\n')
    monkeypatch.setenv("BENCHLAB_B_API_KEY", "two\r")
    assert [b.api_key for b in config.load_settings().backends] == ["one", "two"]


def test_a_key_never_follows_a_server_to_another_address(client, settings):
    server = settings.backends[0]
    server.base_url, server.api_key = "http://127.0.0.1:1", "secret"
    put = lambda **body: client.put("/api/backends/local", json={"kind": "openai", **body}).json()  # noqa: E731
    assert put(base_url="http://127.0.0.1:1/v2") == {"ok": True, "key_removed": False} and server.api_key == "secret"
    assert put(base_url="http://evil.example") == {"ok": True, "key_removed": True} and server.api_key == ""
    assert "secret" not in client.get("/api/config").text


@pytest.mark.parametrize("change", ["moved", "moved, new key", "moved, same key",
                                    "key replaced", "key removed",
                                    "key pasted in New run", "deleted and added again",
                                    "another server that shares the variable"])
def test_a_key_from_the_environment_stays_away_after_a_change(tmp_path, monkeypatch, change):
    """It's still in the environment at the next start, and must not come back for a server it wasn't meant for."""
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "benchlab.toml")
    config.CONFIG_PATH.write_text('[backends.my-box]\nkind = "openai"\nbase_url = "http://127.0.0.1:1"\n')
    monkeypatch.setenv("BENCHLAB_MY_BOX_API_KEY", "secret")
    s, path, name = config.load_settings(), "/api/backends/my-box", "my-box"
    assert s.backends[0].api_key == "secret"
    here, there = {"kind": "openai", "base_url": "http://127.0.0.1:1"}, {"kind": "openai", "base_url": "http://other.example"}
    with TestClient(create_app(s), base_url="http://localhost:8765", headers={"X-Benchlab": "1"}) as c:
        if change == "key pasted in New run":
            assert c.post(path, json={"api_key": "mine"}).status_code == 200
        elif change == "deleted and added again":
            assert c.delete(path).status_code == 200 and c.put(path, json=there).status_code == 200
        elif change == "another server that shares the variable":
            name = "my_box"
            assert c.put("/api/backends/my_box", json=there).status_code == 200
        else:
            body = {"moved": there, "moved, new key": {**there, "api_key": "mine"},
                    "moved, same key": {**there, "api_key": "secret"},
                    "key replaced": {**here, "api_key": "mine"},
                    "key removed": {**here, "clear_key": True}}[change]
            assert c.put(path, json=body).status_code == 200
        now = s.backend(name).api_key
    assert now == {"moved, new key": "mine", "key replaced": "mine", "key pasted in New run": "mine",
                   "moved, same key": "secret"}.get(change, "")         # that last one was typed in for the new address
    again = config.load_settings()
    assert again.backend(name).api_key == now
    if name == "my_box":
        assert again.backend("my-box").api_key == "secret"              # the one it was meant for keeps it


def test_other_changes_keep_the_key_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "benchlab.toml")
    config.CONFIG_PATH.write_text('[backends.b]\nkind = "openai"\nbase_url = "http://127.0.0.1:1"\n')
    monkeypatch.setenv("BENCHLAB_B_API_KEY", "secret")
    s = config.load_settings()
    with TestClient(create_app(s), base_url="http://localhost:8765", headers={"X-Benchlab": "1"}) as c:
        c.put("/api/backends/b", json={"kind": "openai", "base_url": "http://127.0.0.1:1/v2", "load_timeout": 60})
    assert "secret" not in config.CONFIG_PATH.read_text()
    assert config.load_settings().backends[0].api_key == "secret"
    monkeypatch.setenv("BENCHLAB_B_URL", "http://127.0.0.1:7")          # an address of its own: the two belong together
    b = config.load_settings().backends[0]
    assert (b.base_url, b.api_key) == ("http://127.0.0.1:7", "secret")


def test_a_run_from_before_quants_were_kept_takes_it_from_the_name():
    class Old:
        def __init__(self, info):
            models = [{"model": "Next Q2_0", "status": "done", "info": info}]
            self.run = lambda _id: {"config": {}, "hardware": None, "models": models}

        def results(self, run_id):
            return []
    assert run_report(Old({}), 1)["models"][0]["info"]["gguf_variant"] == "Q2_0"
    assert run_report(Old({"gguf_variant": "UD-Q4_K_XL"}), 1)["models"][0]["info"]["gguf_variant"] == "UD-Q4_K_XL"


def test_a_leaderboard_row_is_one_run(client, model_server):
    first, last = run(client, overrides={"arithmetic": 30}), run(client, seed=6, profile="medium", overrides={"arithmetic": 16})
    rows = client.get("/api/leaderboard").json()
    assert [(r["run"], r["profile"]) for r in rows] == [(last, "medium"), (first, "light")]
    for r in rows:
        own = client.get(f"/api/runs/{r['run']}/report").json()["models"][0]
        assert own.pop("run_id") == r["run"] and {k: r[k] for k in own} == own


def test_what_counts_as_good_can_be_changed(client):
    shown = lambda: client.get("/api/config").json()["limits"]  # noqa: E731
    assert shown()["usual_questions"]["light"] == 178
    assert client.put("/api/limits", json={"speed": [200, 100, 50], "slow": 3}).status_code == 200
    assert (shown()["speed"], shown()["slow"], shown()["scores"]) == ([200, 100, 50], 3, [90, 80, 70])
    assert config.load_settings().limits == {"speed": [200, 100, 50], "slow": 3}
    for wrong in ({"speed": [50, 60, 70]}, {"speed": [50, None, 20]}, {"time": {"light": [15, 30]}}, {"energy_as": "x"},
                  {"bolt": 20}, {"nope": 1}, {"graph": {"score": 100, "speed": 50}}, {"graph": {"score": 90, "speed": 0}},
                  {"graph": {"score": None, "speed": 50}}, {"graph": {"score": 90}}):
        assert client.put("/api/limits", json=wrong).status_code == 400, wrong
    assert shown()["speed"] == [200, 100, 50]
    client.put("/api/limits", json={})
    assert shown()["speed"] == [50, 40, 20]


def test_limits_edited_by_hand_into_nonsense_are_ignored():
    limits.apply_config({"speed": "fast", "slow": 4, "what": 1, "energy": [0.15, 0.25, 0.5]})      # an older energy
    assert limits.CURRENT["energy"] == limits.DEFAULTS["energy"]
    assert (limits.CURRENT["speed"], limits.CURRENT["slow"], "what" in limits.CURRENT) == ([50, 40, 20], 4, False)
    limits.apply_config({})


def test_a_server_can_have_a_computer_of_its_own(client, model_server):
    server = {"kind": "openai", "base_url": f"http://127.0.0.1:{model_server.server_port}"}
    assert client.put("/api/backends/local", json={**server, "hardware": {"gpu_memory_gb": "much"}}).status_code == 400
    for body in ({**server, "hardware": {"gpu": "2 × RTX 4090", "ram_gb": ""}}, server):       # not mentioned: kept
        assert client.put("/api/backends/local", json=body).status_code == 200
    assert client.get("/api/config").json()["backends"][0]["hardware"] == {"gpu": "2 × RTX 4090"}
    run(client)
    assert client.get("/api/leaderboard").json()[0]["speed"]["hardware"]["gpu"] == "2 × RTX 4090"


def test_hardware_can_be_corrected(client):
    found = client.get("/api/config").json()["hardware"]["detected"]
    r = client.put("/api/hardware", json={"ram_gb": "64", "gpu": " RTX 9 ", "cpu": ""}).json()["hardware"]
    assert r["custom"] == {"ram_gb": 64, "gpu": "RTX 9"} and r["current"]["cpu"] == found["cpu"]
    assert client.put("/api/hardware", json={"ram_gb": "lots"}).status_code == 400
    assert client.put("/api/hardware", json={}).json()["hardware"]["current"] == found


def test_strange_answers_can_be_saved_and_graded(settings):
    half = "\ud83d"
    resp = _whole(ModelResponse(content=f"a{half}\ude00 b{half}", tool_calls=[{"name": f"f{half}", "arguments": {"x": half}}]))
    assert resp.content == "a\U0001f600 b\ufffd" and resp.tool_calls == [{"name": "f\ufffd", "arguments": {"x": "\ufffd"}}]
    deep = {}
    for _ in range(100_000):
        deep = {"a": deep}
    assert "too deeply" in str(_whole(ModelResponse(tool_calls=[{"name": "f", "arguments": deep}])).tool_calls)
    tidy = _tidy(ModelResponse(content="a" + " " * 90_000 + "\n" * 90_000 + "    b" + " " * 800 + "c"))
    assert tidy.content == "a" + "\n" * 500 + "    b" + " " * 800 + "c"


# ---------------------------------------------------------------- schedule

def test_a_run_whose_server_is_off_waits_for_it(settings, monkeypatch):
    db, runner, now = DB(settings.db_path), Runner(settings, DB(settings.db_path)), time.time()
    db.schedule_add(now - 60, CFG)
    monkeypatch.setattr(runner, "start", lambda _: (_ for _ in ()).throw(ValueError("It is offline.")))
    scheduler.start_due(db, runner, now)
    [job] = db.schedule_list()
    assert job["message"] == "Waiting: It is offline."
    monkeypatch.setattr(runner, "start", lambda _: 7)
    scheduler.start_due(db, runner, now)
    [job] = db.schedule_list(include_done=True)
    assert (job["status"], job["run_id"], job["message"]) == ("started", 7, "")


def test_repeats_keep_their_time_of_day(settings, monkeypatch):
    db = DB(settings.db_path)
    monkeypatch.setattr(Runner, "start", lambda *_: 7)
    at = (datetime.now() - timedelta(days=3, minutes=5)).timestamp()
    db.schedule_add(at, CFG, "daily")
    now = time.time()
    scheduler.start_due(db, Runner(settings, db), now)
    begun, nxt = db.schedule_list(include_done=True)
    assert begun["status"] == "started" and nxt["status"] == "waiting" and nxt["at"] > now
    assert datetime.fromtimestamp(nxt["at"]).time() == datetime.fromtimestamp(at).time()


def test_a_scheduled_run_can_start_early(settings, monkeypatch):
    db, runner, now = DB(settings.db_path), Runner(settings, DB(settings.db_path)), time.time()
    monkeypatch.setattr(runner, "start", lambda _: 7)
    for repeat in ("", "daily"):
        db.schedule_add(now + 3600, CFG, repeat)
    for job in db.schedule_list():
        assert scheduler.begin(db, runner, job, now) == 7
    [again] = db.schedule_list()                                    # the daily one still runs at its usual time
    assert again["repeat"] == "daily" and again["at"] == pytest.approx(now + 3600)


def test_a_night_without_that_time_is_skipped(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Dublin")
    time.tzset()
    try:
        at = datetime(2027, 3, 27, 1, 30).timestamp()               # the clocks go from 1:00 to 2:00 the next night
        assert datetime.fromtimestamp(scheduler.next_time(at, "daily", at)) == datetime(2027, 3, 29, 1, 30)
    finally:
        monkeypatch.undo()
        time.tzset()


def test_run_config_reads_configs_of_old_runs():
    cfg = RunConfig(**{**CFG, "thinking": "on", "something_old": 1})
    assert cfg.thinking == "on" and "something_old" not in cfg.model_dump()


def test_no_benchmarks_means_none(client):
    assert client.post("/api/plan", json={**CFG, "benchmarks": []}).json()["items_per_model"] == 0
    assert client.post("/api/runs", json={**CFG, "benchmarks": []}).status_code == 400


def test_saving_a_server_keeps_what_the_form_does_not_show(client):
    address = {"kind": "unsloth", "base_url": "http://127.0.0.1:9"}
    client.put("/api/backends/kept", json={**address, "load_context": 12000})
    client.put("/api/backends/kept", json=address)
    kept = next(b for b in client.get("/api/config").json()["backends"] if b["name"] == "kept")
    assert kept["load_context"] == 12000


def test_quitting_waits_for_one_question_only(settings, model_server):
    model_server.slow = 0.3
    app = create_app(settings)
    with TestClient(app, base_url="http://localhost:8765", headers={"X-Benchlab": "1"}) as client:
        run_id = client.post("/api/runs", json=CFG).json()["run_id"]
        while not DB(settings.db_path).answered(run_id):
            time.sleep(0.05)
        started = time.monotonic()
    app.state.shared.runner.wait()
    assert time.monotonic() - started < 2
    assert DB(settings.db_path).run(run_id)["status"] == "paused"


def test_a_run_of_another_program_is_left_alone(client, settings):
    other = DB(settings.db_path)
    run_id = other.create_run(RunConfig(**CFG).model_dump())

    def started_by(*cmd):
        program = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        with other.conn() as c:
            c.execute("UPDATE runs SET pid=? WHERE id=?", (program.pid, run_id))
        return program

    with started_by(sys.executable, "-c", "input()", "benchlab") as program:
        assert client.post(f"/api/runs/{run_id}/resume").status_code == 409
        assert client.delete(f"/api/runs/{run_id}").status_code == 409
        program.communicate(b"\n")
    with started_by("cat") as program:       # something else has the number now
        assert client.get("/api/runs").json()[0]["status"] == "interrupted"
        program.communicate()


def test_a_resumed_run_adds_up_its_energy_and_thinking(client, model_server, settings, monkeypatch):
    monkeypatch.setattr(GpuSampler, "summary", lambda _: {"gpu_energy_wh": 2.0})
    model_server.says = {"delta": {"content": "ANSWER: 42", "reasoning_content": "hmm"}}
    run_id = run(client, benchmarks=["calendar"], overrides={"calendar": 30})
    db = DB(settings.db_path)
    with db.conn() as c:                                            # as if it was killed after 20 answers
        c.execute("DELETE FROM results WHERE rowid IN (SELECT rowid FROM results ORDER BY rowid DESC LIMIT 10)")
        c.execute("UPDATE runs SET status='interrupted'")
    model_server.says = {"delta": {"content": "ANSWER: 42"}}
    assert client.post(f"/api/runs/{run_id}/resume").status_code == 200
    wait(client)
    info = db.run(run_id)["models"][0]["info"]
    assert (info["gpu_energy_wh"], info["answers_with_thinking"]) == (4, 0.667)


def test_the_running_score_counts_the_answers_from_before_a_pause(client, model_server, settings):
    run_id = run(client, benchmarks=["calendar"], overrides={"calendar": 10})
    with DB(settings.db_path).conn() as c:                          # five right ones and an error, then paused
        c.execute("DELETE FROM results WHERE rowid IN (SELECT rowid FROM results ORDER BY rowid DESC LIMIT 4)")
        c.execute("UPDATE results SET score=1")
        c.execute("UPDATE results SET error='busy', score=0 WHERE rowid=(SELECT max(rowid) FROM results)")
        c.execute("UPDATE runs SET status='paused'")
    assert client.post(f"/api/runs/{run_id}/resume").status_code == 200
    wait(client)
    assert client.get("/api/state").json()["state"]["running_score"] == 0.5


def test_energy_is_noted_during_the_run(client, model_server, settings, monkeypatch):
    noted = []
    monkeypatch.setattr(GpuSampler, "summary", lambda _: {"gpu_energy_wh": 2.0})
    keep = DB.set_model_status
    monkeypatch.setattr(DB, "set_model_status", lambda self, *a: (noted.append(a), keep(self, *a))[1])
    run(client, benchmarks=["calendar"], overrides={"calendar": 25})
    assert sum(a[2] == "running" and a[-1] == {"gpu_energy_wh": 2.0} for a in noted) == 2


@pytest.fixture
def slow_download():
    """A file of 20 MB that takes minutes to arrive."""
    class Slow(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(20 << 20))
            self.end_headers()
            with contextlib.suppress(OSError):
                while True:
                    self.wfile.write(b"x" * (1 << 16))
                    time.sleep(0.05)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/questions.jsonl"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("benches", [["gsm8k"], ["calendar", "gsm8k"]])
def test_pausing_cuts_off_a_download(client, model_server, settings, monkeypatch, slow_download, benches):
    bench = REGISTRY["gsm8k"]
    monkeypatch.setattr(bench, "files", dict.fromkeys(bench.files, (slow_download, "0" * 64)))
    folder = settings.data_dir / "datasets" / "gsm8k"
    folder.mkdir(parents=True)
    (folder / "old.part").touch()
    os.utime(folder / "old.part", (0, 0))
    run_id = client.post("/api/runs", json={**CFG, "benchmarks": benches}).json()["run_id"]
    while not any("Downloading" in line for line in client.get(f"/api/runs/{run_id}/log").json()):
        time.sleep(0.05)
    assert client.post("/api/pause").status_code == 200
    wait(client)
    assert client.get("/api/runs").json()[0]["status"] == "paused"
    assert not (folder / "old.part").exists()
    assert not list(settings.data_dir.rglob("*.part"))
    monkeypatch.setattr(bench, "ensure_data", lambda ctx: None)
    monkeypatch.setattr(bench, "items", REGISTRY["arithmetic"].items)
    assert client.post(f"/api/runs/{run_id}/resume").status_code == 200
    wait(client)
    assert client.get("/api/runs").json()[0]["status"] == "done"


def test_a_model_is_only_run_once(client, model_server):
    run_id = run(client, models=["good", "good"], benchmarks=["calendar"])
    assert len(client.get(f"/api/runs/{run_id}/report").json()["models"]) == 1


def test_a_model_that_says_nothing_does_not_break_the_leaderboard(client, model_server):
    model_server.says = {"finish_reason": "stop", "delta": {}}
    run_id = run(client)
    assert client.get(f"/api/runs/{run_id}/report").json()["models"][0]["overall"] == 0
    assert client.get("/api/leaderboard").status_code == client.get(f"/api/runs/{run_id}/export").status_code == 200


@pytest.fixture
def few_tool_questions(monkeypatch):
    """BFCL without downloading it."""
    tool = {"type": "function", "function": {"name": "f", "description": "", "parameters": {"type": "object", "properties": {}}}}
    rows = [{"id": f"q{i}", "kind": next(iter(_BFCL_KINDS)), "messages": [{"role": "user", "content": f"Do {i}"}],
             "tools": [tool], "want": []} for i in range(40)]
    monkeypatch.setattr(BFCL, "fetch", lambda self, ctx: None)
    monkeypatch.setattr(BFCL, "rows", lambda self, ctx: rows)


def test_asking_for_a_final_answer_offers_the_tools_again(client, model_server, few_tool_questions):
    model_server.says = {"finish_reason": "length", "delta": {"reasoning_content": "hmm"}}
    run(client, benchmarks=["bfcl"], overrides={"bfcl": 2})
    asked = [m for m in model_server.asked if "Say OK" not in str(m["messages"])]
    assert len(asked) == 4 and all(m.get("tools") for m in asked)


class Talker:
    """A model that gives these answers in turn, as (text, why it stopped)."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def chat(self, model, item, opts):
        self.asked.append(item.messages)
        text, why = self.answers.pop(0)
        return ModelResponse(content=text, finish_reason=why, completion_tokens=100, total_time=1.0, ttft=0.1)


@pytest.mark.parametrize("answers, times, score", [
    ([("So it's Monday. **Wait**, let me recount", "length"), ("ANSWER: Thursday", "stop")], 2, 1),
    ([("So it's Monday. **Wait**, let me recount", "length"), ("Thursday", "stop")], 2, 1),
    ([("So it's Monday. Let me recount", "length"), ("Hmm, let me see", "length")], 2, 0),    # only asked once more
    ([("ANSWER: Thursday\n\nLet me check that", "length")], 1, 1),
    ([("It's a Thursday", "stop")], 1, None)])
def test_out_of_room_in_the_answer_itself_still_gets_a_final_answer(settings, tmp_path, answers, times, score):
    bench, talker = REGISTRY["calendar"], Talker(*answers)
    item = Item(id="1", messages=[{"role": "user", "content": f"What day was it?\n{ANSWER_INSTRUCTION} (just the weekday)"}],
                expected="Thursday", max_tokens=1024)
    resp, g = Runner(settings, DB(tmp_path / "x.sqlite"))._answer(talker, "m", bench, item, GenOptions(thinking="off"), None)
    assert len(talker.asked) == times and score in (None, g.score)
    assert ("room ran out" in g.detail) == (times == 2)
    if times == 2:
        assert "recount" in talker.asked[1][1]["content"] and "recount" in resp.content and resp.completion_tokens == 200


def test_only_questions_with_a_final_line_are_asked_again(settings, tmp_path):
    talker = Talker(("def f():\n    return", "length"))
    item = Item(id="1", messages=[{"role": "user", "content": "What day was it?"}], expected="Thursday", max_tokens=1024)
    runner = Runner(settings, DB(tmp_path / "x.sqlite"))
    _, g = runner._answer(talker, "m", REGISTRY["calendar"], item, GenOptions(thinking="off"), None)
    assert len(talker.asked) == 1 and "ran out" not in g.detail


@pytest.mark.parametrize("address", ["localhost:1234", "http://localhost:12x", "http://[::1", "ftp://x", "http://"])
def test_a_wrong_address_is_refused_without_a_trace(client, address):
    assert client.put("/api/backends/typo", json={"base_url": address}).status_code == 400
    assert "typo" not in str(client.get("/api/config").json()["backends"])


def test_the_command_line_finds_the_server_that_has_the_model(settings, model_server):
    settings.backends.insert(0, BackendConfig("closed", "openai", "http://nobody.invalid"))
    assert cli._server_with(settings, "good") == "local"
    with pytest.raises(SystemExit):
        cli._server_with(settings, "unknown")


def test_a_model_that_cannot_use_tools_skips_those_questions(client, model_server, few_tool_questions):
    model_server.no_tools = True
    run_id = run(client, benchmarks=["bfcl", "calendar"], overrides={"bfcl": 40})
    model = client.get(f"/api/runs/{run_id}/report").json()["models"][0]
    assert model["status"] == "done" and list(model["benchmarks"]) == ["calendar"] and not model["speed"]["errors"]
    assert client.get("/api/leaderboard").json()[0]["no_tools"]


def test_the_clock_stops_when_the_run_ends(client, model_server):
    run(client)
    first = client.get("/api/state").json()["state"]["elapsed"]
    time.sleep(0.1)
    assert client.get("/api/state").json()["state"]["elapsed"] == first


def test_restarting_itself(client, model_server, tmp_path):
    assert client.post("/api/restart").status_code == 409        # not started by `benchlab serve`
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    (tmp_path / "benchlab.toml").write_text('[backends.local]\nkind = "openai"\nbase_url = "http://127.0.0.1:9"\n')
    serve = [sys.executable, "-m", "benchlab.cli", "serve", "--port", str(port)]
    env = {**os.environ, "BENCHLAB_HOME": str(tmp_path)}
    with subprocess.Popen(serve, stdout=subprocess.PIPE, text=True, env=env) as program:
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers={"X-Benchlab": "1"}, timeout=30,
                              transport=httpx.HTTPTransport(retries=8)) as api:
                assert "Bench Lab is at" in program.stdout.readline()
                assert api.get("/api/config").json()["can_restart"]
                assert api.post("/api/restart").json() == {"ok": True}
                assert "Bench Lab is at" in program.stdout.readline()       # the same process, started again
                assert api.get("/api/state").json()["busy"] is False
        finally:
            program.terminate()


def test_no_restart_during_a_run_or_into_broken_code(client, model_server, monkeypatch):
    restarts = []
    client.app.state.shared.restart = lambda: restarts.append(1)
    model_server.slow = 0.3
    client.post("/api/runs", json=CFG)
    assert client.post("/api/restart").status_code == 409
    client.post("/api/pause")
    wait(client)
    monkeypatch.setattr(sys, "executable", "false")
    r = client.post("/api/restart")
    assert r.status_code == 500 and "keeps running" in r.json()["detail"] and not restarts


def test_a_models_page_opens_in_a_frame_it_cannot_leave(client, settings):
    run_id = DB(settings.db_path).create_run(RunConfig(**CFG).model_dump())
    file = shot_path(settings.db_path, run_id, "good", "threejs", "ball", "html")
    file.parent.mkdir(parents=True)
    file.write_text("<script>location = 'http://example.com'</script>")
    query = f"run_id={run_id}&model=good&bench=threejs&item_id=ball"
    outer, inner = client.get(f"/api/page?{query}"), client.get(f"/api/page/content?{query}")
    assert "example.com" not in outer.text and "frame-src 'self'" in outer.headers["Content-Security-Policy"]
    assert "example.com" in inner.text and inner.headers["Content-Security-Policy"].startswith("sandbox allow-scripts")
    assert client.get("/api/page?run_id=99&model=good&bench=threejs&item_id=ball").status_code == 404
    assert settings.db_path.stat().st_mode & 0o077 == 0


def test_runs_that_differ_only_in_their_server_are_one(tmp_path):
    db = DB(tmp_path / "r.sqlite")
    unsloth, strata = "unsloth/Qwen4-35B-A3B-GGUF", "Qwen Qwen4-35B-A3B UD-Q4_K_XL"

    def add(backend, model, quant="UD-Q4_K_XL", asked="What is 2 + 2?", status="done", error="", **cfg):
        run_id = db.create_run({"profile": "light", "backend": backend, "thinking": "off", "seed": 7, "models": [model], **cfg})
        item = Item(id="1", messages=[{"role": "user", "content": asked}])
        resp = ModelResponse(content=backend, error=error, completion_tokens=9, total_time=1)
        db.save_result(run_id, model, "arithmetic", item, resp, Grade(1))
        db.set_model_status(run_id, model, status, {"gguf_variant": quant})
        db.set_run_status(run_id, status, 60)
        return run_id

    first = add("Strata", strata)
    alone = [*(add("unsloth", unsloth, **other) for other in (
                 {"quant": "Q4_K_M"}, {"seed": 8}, {"asked": "What is 2 + 3?"}, {"status": "paused"}, {"thinking": "low"},
                 {"error": "timeout"})),
             add("unsloth", "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF"), add("Strata", strata)]      # the last: a repeat
    second = add("unsloth", unsloth)
    third = add("LM Studio", "qwen/qwen4-35b-a3b@ud-q4_k_xl")
    runs = joined_runs(db)
    assert [r["parts"] for r in runs] == [[first, second, third], *([i] for i in reversed(alone))]
    one = runs[0]
    assert (one["id"], one["backends"], one["n_results"], one["elapsed"]) == (first, ["Strata", "unsloth", "LM Studio"], 3, 180)
    assert joined_run(db, second) == joined_run(db, first) == one and joined_run(db, 99) is None
    rep, squares = joined_report(db, one), joined_mosaic(db, one, [])
    assert [(m["run_id"], m["backend"]) for m in rep["models"]] == [(first, "Strata"), (second, "unsloth"), (third, "LM Studio")]
    assert [(m["run_id"], m["model"], len(m["cells"]["arithmetic"])) for m in squares["models"]][:2] == [
        (first, strata, 1), (second, unsloth, 1)]
    assert "server **Strata + unsloth + LM Studio**" in to_markdown(rep) and "Qwen4-35B-A3B (unsloth)" in to_html(rep)
    assert "(unsloth)" not in to_html(joined_report(db, joined_run(db, alone[0])))
    assert {r["run"]: r["number"] for r in leaderboard(db, {p: r["id"] for r in runs for p in r["parts"]})}[second] == first
    db.delete_run(first)      # the others stay one
    assert joined_runs(db)[0]["parts"] == [alone[-1], second, third]
