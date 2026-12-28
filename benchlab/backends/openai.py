"""Any server that speaks OpenAI's API (LM Studio, llama.cpp server, vLLM, ...)."""
from __future__ import annotations

import contextlib
import json
import re
import threading
import time

import httpx

from ..config import BackendConfig
from ..core import Item, ModelResponse
from ..effort import BUDGETS, caps_from_options
from .base import (
    HELLO,
    LIVE,
    Backend,
    BackendError,
    GenOptions,
    ModelInfo,
    Writing,
    a_dict,
    a_number,
    b64,
    context_text,
    patient,
    quant_in,
    split_thinking,
    tokens,
)

# How much a model can read at once, as the different servers call it. The first ones are what it was loaded with.
OPEN_WITH = ("loaded_context", "context_length", "n_ctx", "max_model_len", "max_seq_len", "context_window")
CONTEXT = (*OPEN_WITH, "max_context_length", "n_ctx_train")


# Strata's own packs mix several quantizations, so they go by a name instead
STRATA_PACK = re.compile(r"(?:^|-)(gyro-[sm]|sq-\d+|ultra|compact|balanced)$")


def _first(m: dict, *keys: str):
    """The first of these that a server's description of a model has, in it or in its details."""
    places = [d for d in (m, m.get("meta"), m.get("parameters")) if isinstance(d, dict)]
    return next((d[k] for k in keys for d in places if d.get(k)), None)


def _file_name(path: str) -> str:
    """"Qwen3-8B-Q4_K_M" for "/models/Qwen3-8B-Q4_K_M-00001-of-00002.gguf"."""
    return re.sub(r"(-\d+-of-\d+)?\.gguf$", "", re.split(r"[/\\]", path)[-1], flags=re.I)


class OpenAIBackend(Backend):
    kind = "openai"
    chat_path = "/v1/chat/completions"

    def __init__(self, cfg: BackendConfig):
        super().__init__(cfg)
        self.listed: dict[str, dict] | None = None      # {name here: what the server says about it}, once it was asked
        self.context: int | None = None                 # of the loaded model
        self.opened: dict[str, str] = {}                # {model: what LM Studio calls the copy we had it load}
        self.took: dict[tuple, dict] = {}               # the way of asking for more or less thinking that each model took

    def ping(self) -> dict:
        r = self.http.get(self.base + "/v1/models", timeout=HELLO)
        self.check(r)
        return {"ok": True}

    def list_models(self, refresh: bool = False) -> list[ModelInfo]:
        r = self.http.get(self.base + "/v1/models", timeout=patient(180))
        self.check(r)
        listed = r.json().get("data") or []
        self.add_details(listed)
        listed = [m for m in listed if self.can_chat(m)]
        names = [self.name_of(m) for m in listed]
        names = [name if names.count(name) == 1 else m["id"] for name, m in zip(names, listed, strict=True)]
        self.listed = dict(zip(names, listed, strict=True))
        return [self.describe(name, m) for name, m in self.listed.items()]

    def add_details(self, listed: list[dict]) -> None:
        """What some servers tell only at an address of their own."""
        if not listed:
            return
        if listed[0].get("owned_by") == "llamacpp" and len(listed) == 1:
            if not re.search(r"[/\\]|\.gguf$", listed[0]["id"], re.I):      # a name of the user's choice (--alias)
                file = self._ask("/props").get("model_path")
                if isinstance(file, str):
                    listed[0].setdefault("name", _file_name(file))
        elif not any(_first(m, *CONTEXT) for m in listed):
            # LM Studio, and before its version 0.4. Other servers don't have these.
            rows = self._ask("/api/v1/models").get("models") or self._ask("/api/v0/models").get("data")
            more = {m.get("key") or m.get("id"): m for m in rows if isinstance(m, dict)} if isinstance(rows, list) else {}
            for m in listed:
                extra = dict(more.get(m["id"], {}))
                if isinstance(extra.get("quantization"), dict):
                    extra["quantization"] = extra["quantization"].get("name")
                if loaded := extra.get("loaded_instances"):
                    extra |= {"loaded": True, "loaded_context": a_dict(loaded[0].get("config")).get("context_length")}
                elif extra.get("loaded_context_length"):
                    extra["loaded_context"] = extra["loaded_context_length"]
                m.update({k: v for k, v in extra.items() if k not in m})

    def _ask(self, path: str, timeout: httpx.Timeout = HELLO) -> dict:
        try:
            r = self.http.get(self.base + path, timeout=timeout)
            return a_dict(r.json()) if r.is_success else {}
        except (httpx.HTTPError, ValueError, RuntimeError):     # RuntimeError: the run just ended and closed us
            return {}

    @staticmethod
    def can_chat(m: dict) -> bool:
        writes = a_dict(m.get("architecture")).get("output_modalities")
        return m.get("type") not in ("embedding", "embeddings", "decision") and (not writes or "text" in writes)

    def describe(self, name: str, m: dict) -> ModelInfo:
        quant, size = _first(m, "quantization", "quant"), _first(m, "size_bytes", "size")
        if not isinstance(quant, str):
            quant = quant_in(name) or quant_in(m["id"]) or quant_in(str(_first(m, "ftype")))
            if not quant and m.get("owned_by") == "strata" and (pack := STRATA_PACK.search(m["id"])):
                quant = pack[1].upper() if pack[1].startswith("sq") else pack[1].title()
        return ModelInfo(id=name, backend=self.cfg.name, label=_file_name(name) if re.search(r"\.gguf$", name, re.I) else name,
                         params=context_text(_first(m, *CONTEXT)), quant=quant, size_bytes=size if isinstance(size, int) else 0,
                         loaded="loaded" in (m.get("state"), a_dict(m.get("status")).get("value")) or bool(m.get("loaded")),
                         extra=m)

    def name_of(self, m: dict) -> str:
        """What a model is called here. Some servers use a short id ("q2_0") and send the real name along with it.
        An id with its publisher ("qwen/qwen3-8b") says the most, so that one stays."""
        if "/" in m["id"]:
            return m["id"]
        root, meta = m.get("root"), a_dict(m.get("meta"))        # root, in vLLM and SGLang: where on Hugging Face it's from
        if m.get("parent") or not isinstance(root, str) or not re.fullmatch(r"[\w-][\w.-]*/[\w.-]+", root):
            root = ""                                           # a folder, or a LoRA: a model of its own
        for name in (root, m.get("name"), m.get("display_name"), meta.get("label"), meta.get("name")):
            if isinstance(name, str) and name.strip():
                return " ".join(name.split())[:120]
        return m["id"]

    def _known(self, model: str) -> dict:
        if self.listed is None:
            try:
                self.list_models()
            except (httpx.HTTPError, BackendError, ValueError):
                pass                    # the question itself will show what's wrong
        return (self.listed or {}).get(model, {})

    def server_id(self, model: str) -> str:
        """What the server calls it."""
        return self._known(model).get("id", model)

    def _open(self, model: str, log, context: int) -> None:
        """Have LM Studio load the model with room for this run and no more: too little cuts the long questions off, and too
        much takes graphics memory from the model. The other servers fix this when they start."""
        self.listed = None                          # what's open can have changed since
        about = self._known(model)
        copies, want = about.get("loaded_instances"), min(context, tokens(about.get("max_context_length")) or context)
        if not want or not isinstance(copies, list):
            return
        copies = [c for c in map(a_dict, copies) if isinstance(c.get("id"), str)]
        if len(copies) == 1 and a_dict(copies[0].get("config")).get("context_length") == want:
            return
        try:
            for copy in copies:
                log(f"{model} was already open (context {tokens(a_dict(copy.get('config')).get('context_length')):,}): "
                    f"reloading it with context {want:,}")
                self.check(self.http.post(self.base + "/api/v1/models/unload", json={"instance_id": copy["id"]},
                                          timeout=patient(120)))
            r = self.http.post(self.base + "/api/v1/models/load", json={"model": about["key"], "context_length": want},
                               timeout=patient(self.cfg.load_timeout))
            self.check(r)
            self.opened[model] = str(a_dict(r.json()).get("instance_id") or about["key"])
        except (httpx.HTTPError, BackendError, ValueError) as e:      # the first question makes it load it its own way
            log(f"⚠ {model}: could not set its context to {want:,} ({e})")

    def release(self, model: str) -> None:
        if copy := self.opened.pop(model, None):
            with contextlib.suppress(httpx.HTTPError):
                self.http.post(self.base + "/api/v1/models/unload", json={"instance_id": copy}, timeout=patient(60))

    def prepare(self, model: str, log=print, context: int = 0, cancel=None) -> dict:
        t0 = time.time()
        context = context or self.cfg.load_context or 0
        self._open(model, log, context)
        info = super().prepare(model, log, context, cancel) | {"load_seconds": round(time.time() - t0, 2)}
        self.listed = None              # some servers only know the context now that the model is loaded
        about = self._known(model)
        self.context = tokens(_first(about, *CONTEXT)) or None
        now = tokens(_first(about, *OPEN_WITH))
        if now and context and now < context:
            log(f"⚠ {model} is open with context {now:,}, and this run can need {context:,}: long questions may fail. "
                f"To change it, load the model again in {self.cfg.name}")
        elif context and now >= 2 * context:
            log(f"{model} is open with context {now:,}, and this run needs {context:,}. The scores stay right, but it can be "
                f"slower. To change it, load the model again in {self.cfg.name}")
        quant = self.describe(model, about).quant if about else ""
        return info | ({"context_length": self.context} if self.context else {}) | ({"gguf_variant": quant} if quant else {})

    def computer(self) -> dict:
        if not any(m.get("owned_by") == "strata" for m in (self.listed or {}).values()):
            return super().computer()
        said = self._ask("/api/monitor", LIVE)          # of its own Monitor page, so also when it runs on another computer
        now = a_dict(said.get("hardware"))
        if a_dict(said.get("telemetry")).get("system") != "sensor":       # until then these are made up
            return super().computer()
        names = {"cpu": "cpuLoad", "ram_used": "ramUsedGb", "ram": "ramTotalGb"}
        if now.get("gpus"):
            names |= {"gpu": "gpuLoad", "vram_used": "vramUsedGb", "vram": "vramTotalGb", "watts": "powerW",
                      "degrees": "gpuTempC"}
        return {here: a_number(now, there) for here, there in names.items()}

    def reasoning_caps(self, model: str) -> dict:
        reasoning = a_dict(a_dict(self._known(model).get("capabilities")).get("reasoning"))       # LM Studio
        return caps_from_options(reasoning.get("allowed_options"))

    def _extra_body(self, item: Item, opts: GenOptions) -> dict:
        return {}

    def chat(self, model: str, item: Item, opts: GenOptions) -> ModelResponse:
        body = {
            "model": self.server_id(model),
            "messages": _with_pictures(item),
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": opts.temperature,
            "seed": opts.seed,
            "max_tokens": self._budget(item, opts),
        }
        if item.tools:
            body["tools"] = item.tools
            body["tool_choice"] = "auto"
        body.update(self._extra_body(item, opts))
        asks = self.thinking_asks(opts)
        key = (model, json.dumps(asks[0]))
        refusal = None
        for ask in [self.took[key]] if key in self.took else asks:
            resp = self._stream({**body, **ask})
            if not resp.error:
                self.took[key] = ask
            if not resp.error.startswith(("HTTP 400", "HTTP 422")):
                return resp
            refusal = refusal or resp
        return refusal      # however it's asked: it's about the question itself

    def thinking_asks(self, opts: GenOptions) -> list[dict]:
        """Ways to ask for this much thinking, best first. It isn't standard: some servers want the first field, some the
        second, some refuse a field they don't know, and some models have levels but no "none"."""
        if opts.thinking == "default" or opts.native == {}:
            return [{}]
        off, native = opts.thinking == "off", opts.native or {}
        effort = native.get("reasoning_effort") or ("none" if off else opts.thinking if opts.thinking in BUDGETS else "medium")
        switch = {"chat_template_kwargs": {"enable_thinking": native.get("enable_thinking", not off)}}
        levels = [{"reasoning_effort": e} for e in ([effort, "low"] if effort == "none" else [effort])]
        return [ask for level in levels for ask in ({**level, **switch}, level)] + [switch, {}]

    def _stream(self, body: dict) -> ModelResponse:
        resp = ModelResponse()
        t0 = time.time()
        content, reasoning = [], []
        calls: dict[int, dict] = {}
        now = self.writing[threading.get_ident()] = Writing(body.get("messages") or [], content, reasoning, self.context)
        try:
            with self.http.stream("POST", self.base + self.chat_path, json=body) as r:
                if r.status_code != 200:
                    r.read()
                    resp.error = f"HTTP {r.status_code}: {r.text[:500]}"
                    return resp
                now.ref = r.headers.get("x-unsloth-monitor-id", "")
                complete, unread = False, ""
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        unread = unread or line
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        complete = True
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if chunk.get("error"):
                        resp.error = str(chunk["error"])[:500]
                        break
                    if chunk.get("usage"):
                        u = chunk["usage"]
                        resp.prompt_tokens = tokens(u.get("prompt_tokens")) or resp.prompt_tokens
                        resp.completion_tokens = tokens(u.get("completion_tokens")) or resp.completion_tokens
                    for ch in chunk.get("choices") or []:
                        delta = ch.get("delta") or ch.get("message") or {}
                        piece_r = delta.get("reasoning_content") or delta.get("reasoning") or ""
                        piece_c = delta.get("content") or ""
                        if (piece_r or piece_c or delta.get("tool_calls")) and resp.ttft is None:
                            now.began = time.time()
                            resp.ttft = now.began - t0
                        if piece_r:
                            reasoning.append(piece_r)
                        if piece_c:
                            content.append(piece_c)
                        for tc in delta.get("tool_calls") or []:
                            idx = tc.get("index", len(calls))
                            slot = calls.setdefault(idx, {"name": "", "arguments": ""})
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += fn["name"]
                            if fn.get("arguments"):
                                a = fn["arguments"]
                                slot["arguments"] += a if isinstance(a, str) else json.dumps(a)
                        if ch.get("finish_reason"):
                            resp.finish_reason = ch["finish_reason"]
                            complete = True
                if not complete and not resp.error:
                    resp.error = f"the answer was cut off{f': {unread[:300]}' if unread else ''}"
        except httpx.HTTPError as e:
            resp.error = f"{type(e).__name__}: {e}"
        finally:
            del self.writing[threading.get_ident()]
        resp.total_time = time.time() - t0
        resp.content, resp.reasoning = split_thinking("".join(content), "".join(reasoning))
        for slot in calls.values():
            try:
                args = json.loads(slot["arguments"]) if slot["arguments"] else {}
            except (ValueError, RecursionError):      # also a number of thousands of digits
                args = {"__raw__": slot["arguments"]}
            resp.tool_calls.append({"name": slot["name"], "arguments": args})
        if not resp.completion_tokens:
            # crude estimate when the server sends no usage
            resp.completion_tokens = max(1, (len(resp.content) + len(resp.reasoning)) // 4)
        return resp


def _with_pictures(item: Item) -> list[dict]:
    """OpenAI-style messages; an item's pictures go in front of the text of its (first) question."""
    if not item.images:
        return item.messages
    msgs = [dict(m) for m in item.messages]
    at = next((i for i, m in enumerate(msgs) if m.get("role") == "user"), 0)
    kind = lambda p: "png" if p.lower().endswith(".png") else "jpeg"  # noqa: E731
    msgs[at]["content"] = [{"type": "image_url", "image_url": {"url": f"data:image/{kind(p)};base64,{b64(p)}"}}
                           for p in item.images] + [{"type": "text", "text": msgs[at]["content"]}]
    return msgs
