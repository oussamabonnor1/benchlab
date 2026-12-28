"""Model servers that misbehave: a failed answer must be an error, never an empty answer that gets a score of 0."""
import json
import threading
import time
from base64 import b64encode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from benchlab.backends import BackendError, make_backend
from benchlab.backends.base import GenOptions, ModelInfo, split_thinking
from benchlab.backends.unsloth import UnslothBackend
from benchlab.config import BackendConfig, clean_url
from benchlab.core import Item

QUESTION = Item(id="q", messages=[{"role": "user", "content": "6 x 7?"}])


@pytest.fixture
def answer_from():
    """Ask a server that replies exactly this."""
    servers = []

    def ask(kind: str, body: str, status: int = 200, **headers):
        class Reply(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body.encode())

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Reply)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with make_backend(BackendConfig("x", kind, f"http://127.0.0.1:{server.server_port}", api_key="secret")) as backend:
            return backend.chat("m", QUESTION, GenOptions())

    yield ask
    for server in servers:
        server.shutdown()
        server.server_close()


def sse(*chunks) -> str:
    return "".join(f"data: {c if isinstance(c, str) else json.dumps(c)}\n\n" for c in chunks)


WORD = {"choices": [{"delta": {"content": "42"}}]}
END = {"choices": [{"delta": {}, "finish_reason": "stop"}]}


@pytest.mark.parametrize("count, kept", [
    (7, 7), ("<img src=x onerror=alert(1)>", 0), (float("nan"), 0), (1e30, 0), (-5, 0), ([1], 0)])
def test_a_token_count_is_a_number_or_nothing(answer_from, count, kept):
    assert answer_from("openai", sse({**WORD, "usage": {"prompt_tokens": count}}, "[DONE]")).prompt_tokens == kept
    body = json.dumps({"message": {"content": "42"}, "done": True, "eval_count": count})
    assert answer_from("ollama", body).completion_tokens == kept


def test_a_server_that_is_gone_does_not_make_a_model_blind():
    def gone(request):
        raise httpx.ConnectError("refused")

    with make_backend(BackendConfig("x", "openai", "http://127.0.0.1:9")) as backend:
        backend.http = httpx.Client(transport=httpx.MockTransport(gone))
        with pytest.raises(BackendError):
            backend.can_see("m")


@pytest.mark.parametrize("body", [sse(WORD, "[DONE]"), sse(WORD, END), sse("null", WORD, "[DONE]")])
def test_openai_answers(answer_from, body):
    r = answer_from("openai", body)
    assert (r.content, r.error) == ("42", "")


@pytest.mark.parametrize(("body", "status", "why"), [
    ('{"error": "no such model"}', 200, "no such model"), (sse(WORD), 200, "cut off"), ("", 200, "cut off"),
    ("moved", 307, "307"), ("busy", 503, "503"), (sse({"error": "out of memory"}), 200, "out of memory")])
def test_openai_failures(answer_from, body, status, why):
    assert why in answer_from("openai", body, status, Location="/elsewhere").error


def test_ollama(answer_from):
    word = json.dumps({"message": {"content": "42"}}) + "\n"
    assert "cut off" in answer_from("ollama", word).error
    r = answer_from("ollama", word + json.dumps({"done": True, "eval_count": 1}))
    assert (r.content, r.error) == ("42", "")


def test_a_proxy_never_sees_the_key(answer_from, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")       # nobody is there: using it would fail
    assert answer_from("openai", sse(WORD, "[DONE]")).error == ""


def test_addresses_as_other_programs_show_them():
    assert clean_url(" http://localhost:1234/v1/ ", "openai") == "http://localhost:1234"
    assert clean_url("http://localhost:11434", "ollama") == "http://localhost:11434"


@pytest.mark.parametrize(("content", "answer", "thinking"), [
    ("42", "42", ""), ("<think>six, seven</think>42", "42", "six, seven"), ("six, seven</think>42", "42", "six, seven"),
    ("<think>six, sev", "", "six, sev")])
def test_thinking_left_in_the_answer(content, answer, thinking):
    assert split_thinking(content, "") == (answer, thinking)


def test_studio_model_list_is_renewed_after_its_caller_closed(monkeypatch):
    cfg, fresh = BackendConfig("x", "unsloth", "http://127.0.0.1:9", api_key="secret"), []
    key = (cfg.base_url, cfg.api_key)
    monkeypatch.setattr(UnslothBackend, "_model_cache", {key: (0, [])})
    monkeypatch.setattr(UnslothBackend, "_fetch_models", lambda self: fresh if not self.http.is_closed else None)
    lock = UnslothBackend._model_lock
    with lock, make_backend(cfg) as backend:          # the renewal can only start once the lock is free, after the close
        backend._refresh_in_background(key)
    for _ in range(100):
        if not UnslothBackend._refreshing:
            break
        time.sleep(0.02)
    assert UnslothBackend._model_cache[key][1] is fresh


def test_the_context_shown_is_what_the_model_supports():
    listed = [{"id": "a/loaded-GGUF", "loaded": True, "context_length": 14696,
               "max_context_length": 43264, "native_context_length": 262144},
              {"id": "a/older-studio-GGUF", "max_context_length": 131072}, {"id": "a/unknown-GGUF"}]

    def studio_says(request):
        return httpx.Response(200, json={"data": listed}) if request.url.path == "/v1/models" else httpx.Response(404)

    with make_backend(BackendConfig("x", "unsloth", "http://127.0.0.1:9")) as backend:
        backend.http = httpx.Client(base_url="http://127.0.0.1:9", transport=httpx.MockTransport(studio_says))
        assert [m.params for m in backend._fetch_models()] == ["256k ctx", "128k ctx", ""]


@pytest.mark.parametrize("model, load_id, quant, asked_for", [
    ("org/repo-GGUF", "org/repo-GGUF", "Q8_0", "Q8_0"),             # without it, Studio would download another one
    ("org/repo-GGUF:Q4_0", "org/repo-GGUF", "Q8_0", "Q4_0"),
    ("org/repo-GGUF", "ref:12ab", "Q8_0", None),                    # this is one file already
    ("org/repo", "org/repo", "", None),
])
def test_studio_loads_the_file_that_is_here(model, load_id, quant, asked_for):
    asked = []

    def studio(request):
        if request.url.path == "/v1/load":
            asked.append(json.loads(request.content))
            return httpx.Response(500)
        return httpx.Response(200, json={})

    with UnslothBackend(BackendConfig("x", "unsloth", "http://studio.invalid")) as backend:
        backend.http = httpx.Client(transport=httpx.MockTransport(studio))
        backend._models_cache = [ModelInfo(id=model, backend="x", quant=quant, extra={"load_id": load_id})]
        with pytest.raises(BackendError):
            backend.prepare(model, log=lambda _: None)
    assert (asked[0]["model_path"], asked[0].get("gguf_variant")) == (load_id, asked_for)


def studio(system, entry, headers=None):
    """A pretend Studio. Its answer stops halfway until `go` is set, so there is time to look."""
    halfway, go = threading.Event(), threading.Event()

    class Studio(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            found = {"/api/system": system, "/api/inference/monitor/req1": entry}.get(self.path.split("?")[0])
            body = (found if isinstance(found, str) else json.dumps(found)).encode()
            self.send_response(200 if found is not None else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            for k, v in (headers if headers is not None else {"X-Unsloth-Monitor-ID": "req1"}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(sse(WORD).encode())
            self.wfile.flush()
            halfway.set()
            go.wait(10)
            self.wfile.write(sse(END, "[DONE]").encode())

        def log_message(self, *_):
            pass

    asked: list[str] = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Studio)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, halfway, go, asked


def card(load, held, watts, degrees):
    return {"gpu_utilization_pct": load, "vram_used_gb": held, "memory_total_gb": 8, "power_draw_w": watts,
            "temperature_c": degrees}


SYSTEM = {"cpu": {"usage_percent": 61.5, "logical_count": 32}, "memory": {"total_gb": 64, "available_gb": 20},
          "gpu": {"devices": [card(30, 7, 28, 43), card(50, 1, 12, 40)]}}
ENTRY = {"live_tok_per_sec": 26.5, "live_completion_tokens": 40, "prompt_progress": {"total": 300}, "context_length": 14696}


def look_halfway(system=SYSTEM, entry=ENTRY, headers=None, kind="unsloth", question=QUESTION):
    server, halfway, go, asked = studio(system, entry, headers)
    try:
        with make_backend(BackendConfig("x", kind, f"http://127.0.0.1:{server.server_port}", api_key="secret")) as backend:
            before = backend.live()
            thread = threading.Thread(target=backend.chat, args=("m", question, GenOptions()))
            thread.start()
            assert halfway.wait(10)
            for _ in range(100):        # until the first word has been read
                if any(w.content for w in backend.writing.values()):
                    break
                time.sleep(0.02)
            during = backend.live()
            assert backend.live(have=during["answers"][0]["id"])["answers"][0]["question"] is None if during else True
            go.set()
            thread.join(10)
            return before, during, backend.live(), asked
    finally:
        go.set()
        server.shutdown()
        server.server_close()


def test_studio_says_how_the_answer_in_progress_is_going():
    before, during, after, _ = look_halfway()
    assert before["answers"] == after["answers"] == []
    [answer] = during["answers"]
    assert answer.pop("id")
    assert answer == {"question": "6 x 7?", "pictures": [], "text": "42", "thought": "", "tokens": 40, "speed": 26.5,
                      "read": 300, "read_speed": None, "context": 14696}
    assert during["computer"] == {"cpu": 61.5, "threads": 32, "ram_used": 44, "ram": 64, "gpu": 40, "vram_used": 8, "vram": 16,
                                  "watts": 40, "degrees": 43}


@pytest.mark.parametrize("arguments", ['{"x": ' + "9" * 5000 + "}", '{"x": ' * 100_000, "[" * 100_000 + "]" * 100_000, "no json"])
def test_arguments_that_cannot_be_read_are_kept_as_written(arguments):
    call = {"index": 0, "function": {"name": "f", "arguments": arguments}}
    line = {"choices": [{"delta": {"tool_calls": [call]}, "finish_reason": "stop"}]}

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"data: " + json.dumps(line).encode() + b"\n\ndata: [DONE]\n\n")

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with make_backend(BackendConfig("x", "openai", f"http://127.0.0.1:{server.server_port}")) as backend:
        resp = backend.chat("m", Item(id="q", messages=[{"role": "user", "content": "hi"}]), GenOptions())
    server.shutdown()
    server.server_close()
    assert not resp.error and resp.tool_calls == [{"name": "f", "arguments": {"__raw__": arguments}}]


def test_studio_never_gives_a_model_tools_of_its_own():
    """Python and a terminal on your computer, which `unsloth run` would hand out."""
    backend = UnslothBackend(BackendConfig("x", "unsloth", "http://127.0.0.1:9", api_key="secret"))
    for opts in (GenOptions(thinking="off"), GenOptions(thinking="high"), GenOptions(native={"enable_thinking": True})):
        assert backend._extra_body(Item(id="q", messages=[]), opts)["enable_tools"] is False


def test_the_picture_of_the_question_in_progress(tmp_path):
    (tmp_path / "dot.png").write_bytes(b"a picture")
    question = Item(id="q", messages=[{"role": "user", "content": "How many?"}], images=[str(tmp_path / "dot.png")])
    [answer] = look_halfway(question=question)[1]["answers"]
    assert answer["question"] == "How many?"
    assert answer["pictures"] == ["data:image/png;base64," + b64encode(b"a picture").decode()]


@pytest.mark.parametrize("system, entry, headers", [
    ({}, {}, None), ([], "[]", None), (SYSTEM, ENTRY, {}),
    ({"gpu": {"devices": None}, "cpu": 3}, {"live_tok_per_sec": "<img src=x onerror=alert(1)>"}, None)])
def test_a_studio_that_says_less_gives_no_error(system, entry, headers):
    _, during, _, _ = look_halfway(system, entry, headers)
    assert during["answers"][0]["speed"] is None and during["answers"][0]["text"] == "42"


def test_a_studio_that_stops_talking_sense_gives_nothing():
    assert look_halfway("<html>")[1] == {}


@pytest.mark.parametrize("kind", ["openai", "ollama"])
def test_other_servers_have_no_live_numbers_and_arent_asked(kind):
    server, _, _, asked = studio(SYSTEM, ENTRY)
    with make_backend(BackendConfig("x", kind, f"http://127.0.0.1:{server.server_port}")) as backend:
        assert backend.live() == {}
    server.shutdown()
    server.server_close()
    assert asked == []


def test_nothing_live_once_the_run_has_closed_the_server():
    with UnslothBackend(BackendConfig("x", "unsloth", "http://127.0.0.1:9", api_key="secret")) as backend:
        pass
    assert backend.live() == {}


@pytest.fixture
def picky_server():
    """Refuses questions with a field it doesn't know, and long ones. Keeps what it was asked."""
    class Picky(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"data": self.server.models}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.model = asked["model"]
            self.server.asked.append({k: asked[k] for k in ("reasoning_effort", "chat_template_kwargs") if k in asked})
            refuse = self.server.unknown & set(asked) or "long" in asked["messages"][0]["content"]
            body = b"no such field" if refuse else sse(WORD, END).encode()
            self.send_response(self.server.refusal if refuse else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Picky)
    server.asked, server.unknown, server.refusal, server.models = [], set(), 400, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with make_backend(BackendConfig("x", "openai", f"http://127.0.0.1:{server.server_port}")) as server.backend:
        yield server
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("thinking, sent", [
    ("off", {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}),
    ("low", {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": True}}),
    ("high", {"reasoning_effort": "high", "chat_template_kwargs": {"enable_thinking": True}}),
    ("default", {})])
def test_an_openai_server_is_told_how_much_to_think(picky_server, thinking, sent):
    assert picky_server.backend.chat("m", QUESTION, GenOptions(thinking=thinking)).content == "42"
    assert picky_server.asked == [sent]


@pytest.mark.parametrize("unknown, refusal, works", [
    ({"reasoning_effort"}, 422, {"chat_template_kwargs": {"enable_thinking": False}}),
    ({"chat_template_kwargs"}, 400, {"reasoning_effort": "none"}), ({"reasoning_effort", "chat_template_kwargs"}, 400, {})])
def test_a_server_that_refuses_a_thinking_field_is_asked_without_it(picky_server, unknown, refusal, works):
    picky_server.unknown, picky_server.refusal = unknown, refusal
    for _ in range(2):
        assert picky_server.backend.chat("m", QUESTION, GenOptions(thinking="off")).content == "42"
    assert picky_server.asked[-2:] == [works, works]        # found out once, and remembered


def test_a_refused_question_does_not_turn_the_thinking_setting_off(picky_server):
    long = Item(id="l", messages=[{"role": "user", "content": "too long"}])
    assert picky_server.backend.chat("m", long, GenOptions(thinking="off")).error.startswith("HTTP 400")
    assert picky_server.backend.chat("m", QUESTION, GenOptions(thinking="off")).content == "42"
    assert picky_server.asked[-1]["reasoning_effort"] == "none"
    n = len(picky_server.asked)
    assert picky_server.backend.chat("m", long, GenOptions(thinking="off")).error
    assert len(picky_server.asked) == n + 1                 # by now it's clear that the fields aren't the problem


STRATA = {"id": "q2_0", "object": "model", "meta": {"label": "Qwen3.8-Flash-Next Q2_0", "n_ctx": 131072}}


@pytest.mark.parametrize("listed, names", [
    ([STRATA], ["Qwen3.8-Flash-Next Q2_0"]),
    ([{"id": "big", "name": " Qwen 3\n8B "}, {"id": "c", "display_name": "Claude"}], ["Qwen 3 8B", "Claude"]),
    ([{"id": "qwen/qwen3-8b", "name": "Qwen: Qwen3 8B"}], ["qwen/qwen3-8b"]),               # its id says more
    ([{"id": "a", "name": "Same"}, {"id": "b", "name": "Same"}], ["a", "b"]),               # or they'd be mixed up
    ([{"id": "a", "name": ["odd"], "meta": "odd"}, {"id": "b", "name": ""}], ["a", "b"])])
def test_models_go_by_their_real_name(picky_server, listed, names):
    picky_server.models = listed
    assert [m.id for m in picky_server.backend.list_models()] == names


def test_the_server_is_asked_with_its_own_id(picky_server):
    picky_server.models = [STRATA]
    for name in ("Qwen3.8-Flash-Next Q2_0", "q2_0"):          # by its id too: runs from before, or typed in a terminal
        assert picky_server.backend.chat(name, QUESTION, GenOptions(thinking="off")).content == "42"
        assert picky_server.model == "q2_0"
