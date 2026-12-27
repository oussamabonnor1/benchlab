"""Any server that speaks OpenAI's API (LM Studio, llama.cpp server, vLLM, ...)."""
from __future__ import annotations

import json
import threading
import time

import httpx

from ..core import Item, ModelResponse
from .base import HELLO, Backend, BackendError, GenOptions, ModelInfo, Writing, b64, patient, split_thinking, tokens


class OpenAIBackend(Backend):
    kind = "openai"
    chat_path = "/v1/chat/completions"

    def ping(self) -> dict:
        r = self.http.get(self.base + "/v1/models", timeout=HELLO)
        if r.status_code == 401:
            raise BackendError("The server is there but refused the API key (401). Check it in Settings.")
        r.raise_for_status()
        return {"ok": True}

    def list_models(self, refresh: bool = False) -> list[ModelInfo]:
        r = self.http.get(self.base + "/v1/models", timeout=patient(180))
        if r.status_code == 401:
            raise BackendError("The server wants an API key: add it in Settings.")
        r.raise_for_status()
        out = []
        for m in r.json().get("data", []):
            out.append(ModelInfo(id=m["id"], backend=self.cfg.name, label=m.get("id"),
                                 loaded=bool(m.get("loaded", False)), extra=m))
        return out

    def _extra_body(self, item: Item, opts: GenOptions) -> dict:
        return {}

    def chat(self, model: str, item: Item, opts: GenOptions) -> ModelResponse:
        body = {
            "model": model,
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
        return self._stream(body)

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
