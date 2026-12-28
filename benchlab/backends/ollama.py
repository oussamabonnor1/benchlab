"""Ollama's own API: exact token counts, a `think` switch and an explicit context size."""
from __future__ import annotations

import json
import logging
import threading
import time

import httpx

from ..core import Item, ModelResponse
from ..effort import caps_from_options
from .base import HELLO, Backend, BackendError, GenOptions, ModelInfo, Writing, b64, context_text, patient, split_thinking, tokens

logger = logging.getLogger(__name__)


class OllamaBackend(Backend):
    kind = "ollama"

    def ping(self) -> dict:
        r = self.http.get(self.base + "/api/version", timeout=HELLO)
        self.check(r)
        return {"ok": True, "version": r.json().get("version")}

    def list_models(self, refresh: bool = False) -> list[ModelInfo]:
        r = self.http.get(self.base + "/api/tags", timeout=30)
        r.raise_for_status()
        running = set()
        try:
            running = {m["name"] for m in self.http.get(self.base + "/api/ps", timeout=10).json().get("models", [])}
        except httpx.HTTPError as e:
            logger.debug("Ollama's loaded models: %s", e)
        out = []
        for m in r.json().get("models", []):
            d = m.get("details") or {}
            caps = m.get("capabilities") or []
            if "embedding" in caps and "completion" not in caps:
                continue
            out.append(ModelInfo(id=m["name"], backend=self.cfg.name, label=m["name"],
                                 params=context_text(d.get("context_length") or self._context(m["name"])),
                                 quant=d.get("quantization_level", ""),
                                 size_bytes=m.get("size", 0), loaded=m["name"] in running,
                                 capabilities=caps))
        return out

    def _show(self, model: str) -> dict:
        try:
            r = self.http.post(self.base + "/api/show", json={"model": model}, timeout=HELLO)
            d = r.json() if r.is_success else {}
            return d if isinstance(d, dict) else {}
        except (httpx.HTTPError, ValueError) as e:
            logger.debug("Ollama's description of %s: %s", model, e)
            return {}

    def _context(self, model: str) -> int:
        """Older versions don't have it in the list."""
        return next((n for k, n in (self._show(model).get("model_info") or {}).items() if k.endswith(".context_length")), 0)

    def reasoning_caps(self, model: str) -> dict:
        return caps_from_options((self._show(model).get("thinking") or {}).get("values"))

    def prepare(self, model: str, log=print, context: int = 0, cancel=None) -> dict:
        t0 = time.time()
        log(f"Loading {model} in Ollama...")
        r = self.http.post(self.base + "/api/generate", json={"model": model, "prompt": "", "keep_alive": "30m"},
                           timeout=httpx.Timeout(1800, connect=10))
        if r.status_code >= 400:
            raise BackendError(f"Ollama could not load {model}: {r.text[:300]}")
        super().prepare(model, log)
        quant = (self._show(model).get("details") or {}).get("quantization_level")
        info = {"load_seconds": round(time.time() - t0, 2), **self.memory_info(model)}
        return info | ({"gguf_variant": quant} if quant else {})

    def release(self, model: str) -> None:
        try:
            self.http.post(self.base + "/api/generate", json={"model": model, "keep_alive": 0}, timeout=patient(60))
        except httpx.HTTPError:
            pass

    def memory_info(self, model: str) -> dict:
        try:
            for m in self.http.get(self.base + "/api/ps", timeout=10).json().get("models", []):
                if m["name"] == model:
                    return {"model_mem_mb": round(m.get("size", 0) / 2**20),
                            "model_vram_mb": round(m.get("size_vram", 0) / 2**20),
                            "context_length": m.get("context_length")}
        except httpx.HTTPError as e:
            logger.debug("Ollama's memory use: %s", e)
        return {}

    def chat(self, model: str, item: Item, opts: GenOptions) -> ModelResponse:
        budget = self._budget(item, opts)
        prompt_est = item.context_tokens or sum(len(m.get("content") or "") for m in item.messages) // 3
        num_ctx = max(4096, prompt_est + budget + 256)
        num_ctx = 1 << (num_ctx - 1).bit_length()  # round up to a power of two -> fewer reloads
        body: dict = {
            "model": model,
            "messages": _ollama_pictures([_ollama_msg(m) for m in item.messages], item.images),
            "stream": True,
            "keep_alive": "30m",
            "options": {"temperature": opts.temperature, "seed": opts.seed, "num_predict": budget,
                        "num_ctx": num_ctx},
        }
        if opts.thinking != "default" and opts.native != {}:
            native = opts.native or {}          # one of its own levels, where it has them
            body["think"] = native.get("reasoning_effort") or native.get("enable_thinking", opts.thinking != "off")
        if item.tools:
            body["tools"] = item.tools

        resp = ModelResponse()
        t0 = time.time()
        content, reasoning = [], []
        now = self.writing[threading.get_ident()] = Writing(body["messages"], content, reasoning, num_ctx)

        def attempt(b: dict) -> str | None:
            with self.http.stream("POST", self.base + "/api/chat", json=b) as r:
                if r.status_code != 200:
                    r.read()
                    return f"HTTP {r.status_code}: {r.text[:500]}"
                complete = False
                for line in r.iter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    if chunk.get("error"):
                        return str(chunk["error"])[:500]
                    msg = chunk.get("message") or {}
                    if (msg.get("content") or msg.get("thinking") or msg.get("tool_calls")) and resp.ttft is None:
                        now.began = time.time()
                        resp.ttft = now.began - t0
                    if msg.get("thinking"):
                        reasoning.append(msg["thinking"])
                    if msg.get("content"):
                        content.append(msg["content"])
                    for tc in msg.get("tool_calls") or []:
                        fn = tc.get("function") or {}
                        args = fn.get("arguments")
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except (ValueError, RecursionError):
                                args = {"__raw__": args}
                        resp.tool_calls.append({"name": fn.get("name", ""), "arguments": args or {}})
                    if chunk.get("done"):
                        complete = True
                        resp.prompt_tokens = tokens(chunk.get("prompt_eval_count"))
                        resp.completion_tokens = tokens(chunk.get("eval_count"))
                        resp.finish_reason = chunk.get("done_reason", "")
            return None if complete else "the answer was cut off"

        try:
            err = attempt(body)
            if err and "think" in body and "does not support thinking" in err:
                body.pop("think")  # model has no thinking mode: just run it normally
                err = attempt(body)
            if err:
                resp.error = err
        except (httpx.HTTPError, ValueError, RecursionError) as e:
            resp.error = f"{type(e).__name__}: {e}"
        finally:
            del self.writing[threading.get_ident()]
        resp.total_time = time.time() - t0
        resp.content, resp.reasoning = split_thinking("".join(content), "".join(reasoning))
        return resp


def _ollama_msg(m: dict) -> dict:
    return {k: v for k, v in m.items() if k in ("role", "content", "tool_calls", "images")}


def _ollama_pictures(msgs: list[dict], images: list[str]) -> list[dict]:
    if images:
        at = next((i for i, m in enumerate(msgs) if m.get("role") == "user"), 0)
        msgs[at] = {**msgs[at], "images": [b64(p) for p in images]}
    return msgs
