"""Any server that speaks OpenAI's API (LM Studio, llama.cpp server, vLLM, ...)."""
from __future__ import annotations

import json
import threading
import time

import httpx

from ..core import Item, ModelResponse
from ..effort import BUDGETS
from .base import HELLO, Backend, BackendError, GenOptions, ModelInfo, Writing, b64, patient, split_thinking, tokens


class OpenAIBackend(Backend):
    kind = "openai"
    chat_path = "/v1/chat/completions"
    # Asking for more or less thinking isn't standard: some servers want the first field, some the second, and some refuse a
    # question with a field they don't know. The first set that this server takes is used from then on.
    thinking_fields: tuple[tuple[str, ...], ...] = (("reasoning_effort", "chat_template_kwargs"), ("chat_template_kwargs",),
                                                    ("reasoning_effort",), ())
    server_ids: dict[str, str] | None = None        # {name here: id on the server}, once it was asked

    def ping(self) -> dict:
        r = self.http.get(self.base + "/v1/models", timeout=HELLO)
        self.check(r)
        return {"ok": True}

    def list_models(self, refresh: bool = False) -> list[ModelInfo]:
        r = self.http.get(self.base + "/v1/models", timeout=patient(180))
        self.check(r)
        listed = r.json().get("data", [])
        names = [self.name_of(m) for m in listed]
        names = [name if names.count(name) == 1 else m["id"] for name, m in zip(names, listed, strict=True)]
        self.server_ids = {name: m["id"] for name, m in zip(names, listed, strict=True)}
        return [ModelInfo(id=name, backend=self.cfg.name, label=name, loaded=bool(m.get("loaded", False)), extra=m)
                for name, m in zip(names, listed, strict=True)]

    def name_of(self, m: dict) -> str:
        """What a model is called here. Some servers use a short id ("q2_0") and send the real name along with it.
        An id with its publisher ("qwen/qwen3-8b") says the most, so that one stays."""
        meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
        for name in () if "/" in m["id"] else (m.get("name"), m.get("display_name"), meta.get("label"), meta.get("name")):
            if isinstance(name, str) and name.strip():
                return " ".join(name.split())[:120]
        return m["id"]

    def server_id(self, model: str) -> str:
        """What the server calls it."""
        if self.server_ids is None:
            try:
                self.list_models()
            except (httpx.HTTPError, BackendError, ValueError):
                return model        # the question itself will show what's wrong
        return self.server_ids.get(model, model)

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
        if opts.thinking == "default":
            return self._stream(body)
        off = opts.thinking == "off"
        ask = {"reasoning_effort": "none" if off else opts.thinking if opts.thinking in BUDGETS else "medium",
               "chat_template_kwargs": {"enable_thinking": not off}}
        refusal = None
        for fields in self.thinking_fields:
            resp = self._stream({**body, **{k: ask[k] for k in fields}})
            if not resp.error:
                self.thinking_fields = (fields,)
            if not resp.error.startswith(("HTTP 400", "HTTP 422")):
                return resp
            refusal = refusal or resp
        return refusal      # whatever is asked: it's about the question itself

    def _stream(self, body: dict) -> ModelResponse:
        resp = ModelResponse()
        t0 = time.time()
        content, reasoning = [], []
        calls: dict[int, dict] = {}
        now = self.writing[threading.get_ident()] = Writing(body.get("messages") or [], content, reasoning)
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
                            resp.ttft = time.time() - t0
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
