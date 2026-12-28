"""Model servers that misbehave: a failed answer must be an error, never an empty answer that gets a score of 0."""
import json
import threading
import time
from base64 import b64encode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from benchlab import hardware
from benchlab.backends import BackendError, make_backend
from benchlab.backends.base import GenOptions, ModelInfo, Writing, quant_in, split_thinking
from benchlab.backends.unsloth import UnslothBackend
from benchlab.config import BackendConfig, clean_url
from benchlab.core import Item
from benchlab.effort import caps_from_options, native_request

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


BUSY = {"cpu": 12.5, "threads": 32, "ram_used": 20, "ram": 64, "gpu": 90, "vram_used": 7, "vram": 8, "watts": 100, "degrees": 60}


@pytest.mark.parametrize("here", [True, False])
def test_with_other_servers_bench_lab_looks_for_itself(monkeypatch, here):
    monkeypatch.setattr(hardware.usage, "read", lambda: BUSY)
    monkeypatch.setattr(hardware, "is_here", lambda _: here)
    before, during, after, asked = look_halfway(kind="openai")
    assert before["answers"] == after["answers"] == []
    [answer] = during["answers"]
    assert (answer["question"], answer["text"], answer["tokens"], answer["read"]) == ("6 x 7?", "42", 1, 1)
    assert during["computer"] == (BUSY if here else {})         # we can't look inside another one
    assert not any("monitor" in path for path in asked)


def test_ollamas_answer_in_progress():
    with make_backend(BackendConfig("o", "ollama", "http://10.0.0.9:11434")) as b:
        asked = [{"role": "user", "content": "How many?", "images": ["YWJj"]}]
        b.writing[1] = Writing(asked, ["a", "b"], ["hm"], 8192, time.time() - 2)
        [answer] = b.live()["answers"]
    assert answer["pictures"] == ["data:image/png;base64,YWJj"] and answer["text"] == "ab" and answer["thought"] == "hm"
    assert answer["tokens"] == 3 and 1 < answer["speed"] < 2 and answer["context"] == 8192


@pytest.mark.parametrize("pieces, n", [(["a"] * 50, 50), (["word " * 40], 50)])
def test_tokens_of_an_answer_in_progress(pieces, n):
    assert Writing([], pieces, []).progress(asked=False)["tokens"] == n       # one by one, or many at once


STRATA_NOW = {"telemetry": {"system": "sensor"}, "hardware": {
    "gpus": [{"id": "x"}], "cpuLoad": 72, "gpuLoad": 100, "vramUsedGb": 7.4, "vramTotalGb": 8, "ramUsedGb": 52.8,
    "ramTotalGb": 64, "powerW": 44.3, "gpuTempC": 52}}


def test_strata_says_how_busy_its_computer_is(picky_server, monkeypatch):
    monkeypatch.setattr(hardware.usage, "read", lambda: BUSY)
    picky_server.models, b = [{**STRATA, "owned_by": "strata"}], picky_server.backend
    b.list_models()
    picky_server.pages = {"/api/monitor": STRATA_NOW}
    assert b.live()["computer"] == {"cpu": 72, "ram_used": 52.8, "ram": 64, "gpu": 100, "vram_used": 7.4, "vram": 8,
                                    "watts": 44.3, "degrees": 52}
    picky_server.pages = {"/api/monitor": {**STRATA_NOW, "telemetry": {"system": "none"}}}      # not measured yet
    assert b.live()["computer"] == BUSY
    picky_server.pages = {}
    assert b.live()["computer"] == BUSY


def test_a_loaded_model_says_its_context_and_quant(picky_server):
    picky_server.models = [{**STRATA, "owned_by": "strata"}]
    info = picky_server.backend.prepare("Qwen3.8-Flash-Next Q2_0")
    assert (info["context_length"], info["gguf_variant"]) == (131072, "Q2_0")
    assert picky_server.backend.context == 131072


@pytest.mark.parametrize("open_with, posted", [
    ([], [("load", 15000)]),
    ([131072], [("unload", "copy-0"), ("load", 15000)]),
    ([15000, 4096], [("unload", "copy-0"), ("unload", "copy-1"), ("load", 15000)]),
    ([15000], [])])         # it's right already
def test_lm_studio_loads_with_room_for_this_run(picky_server, open_with, posted):
    copies = [{"id": f"copy-{i}", "config": {"context_length": n}} for i, n in enumerate(open_with)]
    picky_server.models = [LMS]
    picky_server.pages = {"/api/v1/models": {"models": [{**LMS_V1, "loaded_instances": copies}]},
                          "/api/v1/models/load": {"instance_id": "gemma-4-26b"}, "/api/v1/models/unload": {"instance_id": "x"}}
    picky_server.backend.prepare("Gemma 4 26B", log=lambda _: None, context=15000)
    assert [(what, x.get("context_length") or x["instance_id"]) for what, x in picky_server.posted] == posted
    assert all(x["model"] == "gemma-4-26b" for what, x in picky_server.posted if what == "load")
    picky_server.posted.clear()
    picky_server.backend.release("Gemma 4 26B")             # only what Bench Lab opened is closed again
    assert picky_server.posted == ([("unload", {"instance_id": "gemma-4-26b"})] if posted else [])


def test_lm_studio_never_gets_more_than_the_model_can(picky_server):
    picky_server.models = [LMS]
    picky_server.pages = {"/api/v1/models": {"models": [{**LMS_V1, "max_context_length": 8192}]}, "/api/v1/models/load": {"a": 1}}
    picky_server.backend.prepare("Gemma 4 26B", log=lambda _: None, context=15000)
    assert picky_server.posted == [("load", {"model": "gemma-4-26b", "context_length": 8192})]


def test_an_lm_studio_that_refuses_to_load_is_still_asked(picky_server):
    picky_server.models, picky_server.pages, log = [LMS], {"/api/v1/models": {"models": [LMS_V1]}}, []
    picky_server.unknown = {"context_length"}               # refuses the load, and answers questions
    assert picky_server.backend.prepare("Gemma 4 26B", log=log.append, context=15000)["load_seconds"] >= 0
    assert "could not set its context to 15,000" in log[0]


@pytest.mark.parametrize("need, said", [(15000, "The scores stay right"), (100000, None), (200000, "long questions may fail")])
def test_a_context_that_does_not_suit_the_run_is_said(picky_server, need, said):
    picky_server.models, log = [{**STRATA, "owned_by": "strata"}], []         # open with 131,072
    picky_server.backend.prepare("Qwen3.8-Flash-Next Q2_0", log=log.append, context=need)
    assert [said in x and "131,072" in x for x in log] == ([True] if said else [])


@pytest.mark.parametrize("name, quant", [
    ("Qwen3.8-Flash-Next Q2_0", "Q2_0"), ("Mistral 5 Nano NemoChonk-Nano-95B-A7B Ultra", "MXFP4"), ("nemochonk-ultra", "MXFP4"),
    ("org/gemma-4-26B-A4B-it-UD-Q8_K_XL.gguf", "UD-Q8_K_XL"), ("qwen4-35b-a3b-gsq-rco-iq3_s", "IQ3_S"),
    ("mlx-community/Qwen3-8B-4bit", "4bit"), ("turboderp/Qwen3-8B-exl3-4.25bpw", "4.25bpw"), ("nvidia/Qwen3-8B-NVFP4", "NVFP4"),
    ("Qwen/Qwen3-8B-GPTQ-Int4", "INT4"), ("koboldcpp/Qwen3-8B-Q4_K_M", "Q4_K_M"), ("Qwen/Qwen3-8B", ""), ("gpt-oss-20b", ""),
    ("Gemma-4-E4B-Uncensored-HauhauCS-Aggressive", ""), ("Phi Ultra", "")])
def test_the_quantization_in_a_name(name, quant):
    assert quant_in(name) == quant


@pytest.mark.parametrize("id, quant", [
    ("nemochonk-ultra", "MXFP4"), ("nemochonk-compact", "Compact"), ("inkling-2-mini-sq-20", "SQ-20"), ("gyro-gyro-s", "Gyro-S"),
    ("qwen4-35b-a3b-ultra", "Ultra"), ("iq2_xs", "IQ2_XS"), ("something-new", "")])
def test_strata_packs_say_what_they_are(picky_server, id, quant):
    picky_server.models = [{**STRATA, "id": id, "owned_by": "strata", "meta": {"label": f"Some name {id.split('-')[-1]}"}}]
    if id.startswith("nemochonk"):
        picky_server.models[0]["meta"]["label"] = f"Mistral 5 Nano {id}"
    assert picky_server.backend.list_models()[0].quant == quant


def test_nothing_live_once_the_run_has_closed_the_server():
    with UnslothBackend(BackendConfig("x", "unsloth", "http://127.0.0.1:9", api_key="secret")) as backend:
        pass
    assert backend.live() == {}


@pytest.fixture
def picky_server():
    """Refuses questions with a field it doesn't know, and long ones. Keeps what it was asked."""
    class Picky(BaseHTTPRequestHandler):
        def do_GET(self):
            page = {"data": self.server.models} if self.path == "/v1/models" else self.server.pages.get(self.path)
            body = json.dumps(page or {}).encode()
            self.send_response(200 if page else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path in self.server.pages:
                self.server.posted.append((self.path.split("/")[-1], asked))
                return self.do_GET()
            if self.path.endswith("/load"):
                asked["messages"] = [{"content": ""}]
            self.server.model = asked["model"]
            self.server.asked.append({k: asked[k] for k in ("reasoning_effort", "chat_template_kwargs") if k in asked})
            refuse = self.server.unknown & {*asked, asked.get("reasoning_effort")} or "long" in asked["messages"][0]["content"]
            body = b"no such field" if refuse else sse(WORD, END).encode()
            self.send_response(self.server.refusal if refuse else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Picky)
    server.asked, server.unknown, server.refusal, server.models, server.pages = [], set(), 400, [], {}
    server.posted = []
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
    ({"chat_template_kwargs"}, 400, {"reasoning_effort": "none"}),
    ({"none"}, 400, {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": False}}),   # no off
    ({"none", "chat_template_kwargs"}, 400, {"reasoning_effort": "low"}),
    ({"reasoning_effort", "chat_template_kwargs"}, 400, {})])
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


def test_no_off_switch_does_not_cost_the_levels(picky_server):
    picky_server.unknown = {"none"}
    for thinking in ("off", "high"):
        assert picky_server.backend.chat("m", QUESTION, GenOptions(thinking=thinking)).content == "42"
    assert picky_server.asked[-1]["reasoning_effort"] == "high"


# What the engines answer, from their documentation and source:
# (model list, their other pages, name here, label if not the same, context, quant, GB)
LLAMA = {"id": "../models/Llama-3.1-8B-Q4_K_M.gguf", "object": "model", "owned_by": "llamacpp",
         "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
         "meta": {"n_ctx": 8192, "n_ctx_train": 131072, "size": 4912898304, "ftype": "Q4_K - Medium"}}
LMS = {"id": "gemma-4-26b", "object": "model", "owned_by": "organization_owner"}
LMS_V1 = {"type": "llm", "key": "gemma-4-26b", "display_name": "Gemma 4 26B", "size_bytes": 17990911801,
          "quantization": {"name": "Q4_K_M"}, "loaded_instances": [], "max_context_length": 262144,
          "capabilities": {"vision": True, "reasoning": {"allowed_options": ["off", "on"], "default": "on"}}}
LMS_V0 = {"id": "gemma-4-26b", "type": "vlm", "quantization": "4bit", "state": "loaded", "max_context_length": 32768}
ENGINES = {
    "strata": ([STRATA], {}, "Qwen3.8-Flash-Next Q2_0", None, "128k ctx", "Q2_0", 0),
    "llama.cpp": ([LLAMA], {}, LLAMA["id"], "Llama-3.1-8B-Q4_K_M", "8k ctx", "Q4_K_M", 4),
    "llama.cpp --alias": ([{**LLAMA, "id": "mine"}], {"/props": {"model_path": "C:\\m\\Qwen3-8B-UD-Q4_K_XL-00001-of-00002.gguf"}},
                          "Qwen3-8B-UD-Q4_K_XL", None, "8k ctx", "UD-Q4_K_XL", 4),
    "llama.cpp, still loading": ([{**LLAMA, "id": "mine", "meta": None}], {}, "mine", None, "", "", 0),
    "llama.cpp router": ([{"id": "ggml-org/gemma-3-4b-it-GGUF:Q4_K_M", "status": {"value": "loaded"}}], {},
                         "ggml-org/gemma-3-4b-it-GGUF:Q4_K_M", None, "", "Q4_K_M", 0),
    "vllm": ([{"id": "Qwen/Qwen3-8B-AWQ", "root": "Qwen/Qwen3-8B-AWQ", "parent": None, "max_model_len": 40960}], {},
             "Qwen/Qwen3-8B-AWQ", None, "40k ctx", "AWQ", 0),
    "vllm --served-model-name": ([{"id": "main", "root": "Qwen/Qwen3-8B-FP8", "parent": None, "max_model_len": 40960}], {},
                                 "Qwen/Qwen3-8B-FP8", None, "40k ctx", "FP8", 0),
    "vllm, a LoRA": ([{"id": "sql", "root": "me/sql-lora", "parent": "Qwen/Qwen3-8B", "max_model_len": None}], {},
                     "sql", None, "", "", 0),
    "vllm, a folder": ([{"id": "main", "root": "/data/qwen", "max_model_len": 4096}], {}, "main", None, "4k ctx", "", 0),
    "lm studio": ([LMS], {"/api/v1/models": {"models": [LMS_V1]}}, "Gemma 4 26B", None, "256k ctx", "Q4_K_M", 16),
    "lm studio, loaded": ([LMS], {"/api/v1/models": {"models": [
        {**LMS_V1, "loaded_instances": [{"config": {"context_length": 4096}}]}]}}, "Gemma 4 26B", None, "4k ctx", "Q4_K_M", 16),
    "lm studio before 0.4": ([LMS], {"/api/v0/models": {"data": [LMS_V0]}}, "gemma-4-26b", None, "32k ctx", "4bit", 0),
    "tabbyapi": ([{"id": "Qwen3-8B-exl3-4bit", "parameters": {"max_seq_len": 16384}}], {},
                 "Qwen3-8B-exl3-4bit", None, "16k ctx", "4bit", 0),
    "koboldcpp": ([{"id": "koboldcpp/Qwen3-8B-Q5_K_S", "root": "koboldcpp"}], {},
                  "koboldcpp/Qwen3-8B-Q5_K_S", None, "", "Q5_K_S", 0),
    "only an id": ([{"id": "model"}], {}, "model", None, "", "", 0),
}


@pytest.mark.parametrize("engine", ENGINES)
def test_every_engine_says_what_it_runs(picky_server, engine):
    picky_server.models, picky_server.pages, name, label, context, quant, gb = ENGINES[engine]
    asked_as = picky_server.models[0]["id"]
    m, = picky_server.backend.list_models()
    assert (m.id, m.label, m.params, m.quant, m.size_bytes >> 30) == (name, label or name, context, quant, gb)
    assert m.loaded == (engine in ("llama.cpp router", "lm studio, loaded", "lm studio before 0.4"))
    picky_server.backend.chat(name, QUESTION, GenOptions(thinking="off"))
    assert picky_server.model == asked_as


def test_models_that_cannot_chat_are_not_listed(picky_server):
    picky_server.models = [LMS, {"id": "nomic"}, {"id": "voice", "architecture": {"output_modalities": ["audio"]}}]
    picky_server.pages = {"/api/v1/models": {"models": [LMS_V1, {"type": "embedding", "key": "nomic"}]}}
    assert [m.id for m in picky_server.backend.list_models()] == ["Gemma 4 26B"]


@pytest.mark.parametrize("options, off, high", [
    (["off", "on"], {"enable_thinking": False}, {"enable_thinking": True}),
    ([False, True], {"enable_thinking": False}, {"enable_thinking": True}),
    (["low", "medium", "high"], {"reasoning_effort": "low"}, {"reasoning_effort": "high"}),
    ([False, "low", "max"], {"enable_thinking": False}, {"enable_thinking": True, "reasoning_effort": "max"}),
    ([True], {}, {"enable_thinking": True}), ([False], {}, {}), ([], None, None), (None, None, None), ("odd", None, None)])
def test_the_thinking_controls_a_server_lists(options, off, high):
    caps = caps_from_options(options)
    assert (native_request("off", caps)[0], native_request("high", caps)[0]) == (off, high)


def test_lm_studio_says_how_a_model_thinks(picky_server):
    levels = {**LMS_V1, "capabilities": {"reasoning": {"allowed_options": ["low", "medium", "high"]}}}
    picky_server.models, picky_server.pages = [LMS], {"/api/v1/models": {"models": [levels]}}
    caps = picky_server.backend.reasoning_caps("Gemma 4 26B")
    picky_server.backend.chat("Gemma 4 26B", QUESTION, GenOptions(thinking="off", native=native_request("off", caps)[0]))
    assert picky_server.asked[-1]["reasoning_effort"] == "low"      # it can't be off


@pytest.mark.parametrize("details, shown, context", [
    ({"context_length": 32768, "parameter_size": "8B", "quantization_level": "Q4_K_M"}, {}, "32k ctx"),
    ({"parameter_size": "8B", "quantization_level": "Q4_K_M"}, {"model_info": {"qwen3.context_length": 40960}}, "40k ctx"),
    ({"quantization_level": "Q4_K_M"}, {}, "")])
def test_ollama_says_what_it_runs(picky_server, details, shown, context):
    picky_server.pages = {"/api/tags": {"models": [{"name": "qwen3:8b", "size": 1, "details": details}]}, "/api/show": shown}
    with make_backend(BackendConfig("o", "ollama", picky_server.backend.base)) as b:
        m, = b.list_models()
        assert (m.id, m.params, m.quant) == ("qwen3:8b", context, "Q4_K_M")


@pytest.mark.parametrize("values, thinking, think", [
    (["low", "medium", "high"], "off", "low"), (["low", "medium", "high"], "high", "high"), ([False, True], "off", False),
    ([False, True], "low", True), ([False], "high", None), (None, "off", False), (None, "medium", True)])
def test_ollama_is_told_how_much_to_think(picky_server, monkeypatch, values, thinking, think):
    picky_server.pages = {"/api/show": {"thinking": {"values": values}} if values else {}}
    with make_backend(BackendConfig("o", "ollama", picky_server.backend.base)) as b:
        native = native_request(thinking, b.reasoning_caps("m"))[0]
        sent = []
        stream = b.http.stream
        monkeypatch.setattr(b.http, "stream", lambda *a, json, **k: (sent.append(json), stream(*a, json=json, **k))[1])
        b.chat("m", QUESTION, GenOptions(thinking=thinking, native=native))
    assert sent[0].get("think") == think and ("think" in sent[0]) == (think is not None)
