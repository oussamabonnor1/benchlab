"""Unsloth Studio: OpenAI's API, plus its own way of listing and loading models."""
from __future__ import annotations

import copy
import json
import logging
import math
import threading
import time
import uuid

import httpx

from ..core import Item, whole
from .base import HELLO, BackendError, GenOptions, ModelInfo, Writing, patient
from .openai import OpenAIBackend

logger = logging.getLogger(__name__)
LIVE = httpx.Timeout(5, connect=2)       # for numbers that are old a second later


class UnslothBackend(OpenAIBackend):
    kind = "unsloth"
    on_gpu: float | None = None      # the share of the loaded model that is on the graphics card

    def ping(self) -> dict:
        h = self.http.get(self.base + "/api/health", timeout=HELLO)
        h.raise_for_status()
        info = {"ok": True, "service": h.json().get("service")}
        if not self.cfg.api_key:
            raise BackendError("Unsloth Studio is reachable, but no API key is configured. "
                               "Create one in Studio (Settings -> API keys, access: Full) and add it in Settings.")
        r = self.http.get(self.base + "/v1/status", timeout=15)
        if r.status_code == 401:
            raise BackendError("Unsloth Studio refused the API key (401). Check it in Settings.")
        if r.status_code == 403:
            raise BackendError("API key lacks permission. Create a key with 'Full' access so models can be loaded.")
        r.raise_for_status()
        info["status"] = _pick(r.json(), "active_model", "model_identifier", "loaded")
        return info

    # Studio's /v1/models takes ~30 s (it scans every model folder), so the list is cached per server
    # for MODEL_TTL seconds and shared by the UI and the runner. Only "which model is loaded" is re-read
    # each time, from /v1/status, which is instant.
    MODEL_TTL = 600
    _model_cache: dict = {}
    _model_lock = threading.Lock()

    def list_models(self, refresh: bool = False) -> list[ModelInfo]:
        key = (self.base, self.cfg.api_key)
        hit = UnslothBackend._model_cache.get(key)
        if hit and not refresh and time.time() - hit[0] > self.MODEL_TTL:
            self._refresh_in_background(key)  # stale: answer now, update for next time
        elif refresh or not hit:
            with UnslothBackend._model_lock:
                hit = UnslothBackend._model_cache.get(key)
                if refresh or not hit:
                    hit = (time.time(), self._fetch_models())
                    UnslothBackend._model_cache[key] = hit
        models = [copy.copy(m) for m in hit[1]]
        try:
            st = self.status()
            live = {st.get("active_model"), st.get("model_identifier")} | {
                x for x in (st.get("loaded") or []) if isinstance(x, str)}
            live.discard(None)
            for m in models:
                names = {m.id, m.extra.get("load_id"), m.extra.get("display_name")}
                variant_ok = ":" not in m.id or m.id.rsplit(":", 1)[1] == st.get("gguf_variant")
                m.loaded = bool(names & live) and variant_ok
        except httpx.HTTPError as e:      # the list is still right, only which model is loaded may be out of date
            logger.debug("Studio status: %s", e)
        return models

    _refreshing: set = set()

    def _refresh_in_background(self, key) -> None:
        if key in UnslothBackend._refreshing:
            return
        UnslothBackend._refreshing.add(key)

        def work():
            try:
                with UnslothBackend._model_lock, UnslothBackend(self.cfg) as own:       # self is closed by its caller
                    UnslothBackend._model_cache[key] = (time.time(), own._fetch_models())
            except (httpx.HTTPError, BackendError, ValueError) as e:      # keep the old list
                logger.info("Couldn't refresh Studio's model list: %s", e)
            finally:
                UnslothBackend._refreshing.discard(key)
        threading.Thread(target=work, daemon=True).start()

    def _fetch_models(self) -> list[ModelInfo]:
        models = OpenAIBackend.list_models(self)
        for m in models:
            e = m.extra
            m.quant = e.get("quant") or e.get("gguf_variant") or ""
            base = e.get("display_name") or m.id.split("/")[-1]
            # quant-specific entries look like "org/repo-GGUF:Q8_0"
            m.label = f"{base} ({m.id.rsplit(':', 1)[1]})" if ":" in m.id else base
            # What the model supports. Studio's "max" gets much smaller while a model is loaded.
            ctx = e.get("native_context_length") or e.get("max_context_length")
            m.params = f"{ctx // 1024}k ctx" if ctx else ""
            st = (e.get("status") or {}).get("value", "")
            m.loaded = bool(e.get("loaded")) or st == "loaded"

        # Join with Studio's local inventory to learn where each model lives. Models found in LM Studio's
        # folder must be loaded by their opaque `ref:` id: loading them by the Hugging Face name makes
        # Studio start downloading that repo from the Hub instead.
        inventory: dict[str, list[dict]] = {}
        try:
            d = self.http.get(self.base + "/api/models/local", timeout=patient(60)).json()
            rows = d if isinstance(d, list) else (d.get("models") or d.get("data") or d.get("items") or [])
            for row in rows:
                inventory.setdefault(row.get("model_id") or row.get("id"), []).append(row)
        except (httpx.HTTPError, ValueError, AttributeError) as e:      # older Studio: use the plain ids
            logger.info("Studio's local model list isn't available: %s", e)
        for m in models:
            rows = inventory.get(m.id.split(":", 1)[0], [])
            complete = [r for r in rows if not r.get("partial")]
            pick = next((r for r in complete if str(r.get("id", "")).startswith("ref:")), None) or \
                next(iter(complete), None)
            if pick:
                m.extra["load_id"] = pick["id"]
                m.extra["source"] = pick.get("source") or ""
            elif rows:
                m.extra["source"] = rows[0].get("source") or ""
                m.extra["partial"] = True
            if m.extra.get("source") == "lmstudio":
                m.label += "  · LM Studio"
            if m.extra.get("partial"):
                m.label += "  · incomplete download"

        # Only text-generation models: Studio tags image/video/speech models with a `task`
        def is_chat(m: ModelInfo) -> bool:
            task = (m.extra.get("task") or "text-generation").lower()
            if task not in ("text-generation", "chat", "image-text-to-text", "text2text-generation"):
                return False
            if m.extra.get("audio_workflows"):
                return False
            mods = m.extra.get("output_modalities")
            return not mods or "text" in mods
        # A loaded LM Studio model is also listed under its bare display name: drop that alias
        named = {m.extra.get("display_name") for m in models if "/" in m.id}
        models = [m for m in models if "/" in m.id or m.id not in named]

        # A model with several quant files is listed once plain ("org/repo") and once per quant
        # ("org/repo:Q4_K_M", "org/repo:Q8_0"). The plain entry is just the default quant again, so keep
        # only the per-quant entries (they pin the exact file) and give them the plain entry's details.
        variants: dict[str, list[ModelInfo]] = {}
        for m in models:
            if ":" in m.id:
                variants.setdefault(m.id.split(":", 1)[0], []).append(m)
        kept = []
        for m in models:
            vs = variants.get(m.id) if ":" not in m.id else None
            if vs and (not m.quant or any(v.quant == m.quant for v in vs)):
                for v in vs:
                    v.params = v.params or m.params
                    for k in ("max_context_length", "native_context_length", "load_id", "source"):
                        if m.extra.get(k) and not v.extra.get(k):
                            v.extra[k] = m.extra[k]
                continue
            kept.append(m)
        return [m for m in kept if is_chat(m)]

    def status(self) -> dict:
        r = self.http.get(self.base + "/v1/status", timeout=30)
        r.raise_for_status()
        return r.json()

    def can_see(self, model: str) -> bool:
        st = self.status()
        if st.get("is_vision") is None:
            return super().can_see(model)
        return bool(st["is_vision"]) and not st.get("disable_vision") and super().can_see(model)

    def _is_loaded(self, model: str) -> bool:
        st = self.status()
        ids = {st.get("active_model"), st.get("model_identifier")}
        for x in st.get("loaded") or []:
            if isinstance(x, str):
                ids.add(x)
            elif isinstance(x, dict):
                ids.update({x.get("id"), x.get("model"), x.get("model_identifier"), x.get("public_id")})
        entry = next((m for m in self._cached_models() if m.id == model), None)
        names = {model, model.split(":", 1)[0].split("/")[-1]}
        if entry:
            names |= {entry.extra.get("load_id"), entry.extra.get("display_name")}
        want_variant = model.split(":", 1)[1] if ":" in model else None
        if want_variant and st.get("gguf_variant") and st.get("gguf_variant") != want_variant:
            return False
        return bool(names & (ids - {None}))

    def prepare(self, model: str, log=print, context: int = 0, cancel=None) -> dict:
        # Always a fresh load with Bench Lab's own settings, even if the model is already open: one opened by hand can
        # have another context size (slower, or too small) or other options, and then its speed isn't comparable.
        t0 = time.time()
        info: dict = {}
        want = context or self.cfg.load_context or 0
        try:
            st = self.status()
            if st.get("active_model") and self._is_loaded(model):
                log(f"{model} was already open in Studio (context {st.get('context_length') or 0:,}): "
                    f"reloading it with Bench Lab's own settings{f' (context {want:,})' if want else ''}")
        except httpx.HTTPError:
            pass
        log(f"Loading {model} in Unsloth Studio (this can take a while)...")
        entry = next((m for m in self._cached_models() if m.id == model), None)
        if entry and entry.extra.get("partial"):
            raise BackendError(f"{model} is an incomplete download in Studio - finish or delete it in Studio first.")
        load_path = (entry.extra.get("load_id") if entry else None) or model.split(":", 1)[0]
        body = {"model_path": load_path, "max_seq_length": want,
                "force_reload": True, "use_saved_settings": False, "force_cancel_active": False}
        if ":" in model:  # e.g. "org/repo-GGUF:Q8_0" -> pick that quant
            body["gguf_variant"] = model.split(":", 1)[1]
        elif entry and entry.quant and not load_path.startswith("ref:"):
            body["gguf_variant"] = entry.quant      # or Studio takes its favourite one, and downloads that if it isn't here
        load_id = f"benchlab-{uuid.uuid4().hex[:12]}"
        body["load_request_id"] = load_id
        box: dict = {}

        def do_load():
            try:
                box["r"] = self.http.post(self.base + "/v1/load", json=body,
                                          timeout=httpx.Timeout(self.cfg.load_timeout + 60, connect=10))
            except httpx.HTTPError as e:
                box["err"] = e

        th = threading.Thread(target=do_load, daemon=True)
        th.start()
        next_note = time.time() + 60
        while th.is_alive():
            th.join(2)
            waited = time.time() - t0
            if cancel is not None and cancel.is_set():
                self._cancel_load(model, load_id)
                raise BackendError("load cancelled")
            if waited > self.cfg.load_timeout:
                self._cancel_load(model, load_id)
                raise BackendError(
                    f"Studio did not finish loading {model} within {self.cfg.load_timeout}s, so the load was "
                    "cancelled. Check Studio (try loading the model in its UI, or restart Studio); raise "
                    "the loading time limit in Settings for very large models.")
            if time.time() > next_note:
                next_note = time.time() + 60
                try:
                    pr = self.http.get(self.base + "/v1/load-progress", timeout=10).json()
                    frac = pr.get("fraction") or 0
                    log(f"  still loading ({waited:.0f}s)" + (f" - {frac:.0%} of weights read" if frac else
                                                              " - Studio reports no progress yet"))
                except (httpx.HTTPError, ValueError, AttributeError):
                    log(f"  still loading ({waited:.0f}s)")
        if "err" in box:
            raise BackendError(f"Load request failed: {box['err']}")
        r = box["r"]
        text = r.text.strip()
        if r.status_code >= 400:
            raise BackendError(f"Load failed: HTTP {r.status_code}: {text[:400]}")
        try:
            payload = json.loads(text) if text else {}
        except json.JSONDecodeError:
            # padded/streamed body: take the last JSON object
            payload = json.loads(text[text.rfind("\n{") + 1:]) if "\n{" in text else {}
        if isinstance(payload, dict) and payload.get("memory_warning"):
            log(f"Studio warning: {payload['memory_warning']}")
        # wait until it reports ready
        for _ in range(120):
            try:
                st = self.status()
                if not st.get("loading") and (self._is_loaded(model) or st.get("active_model")):
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        super().prepare(model, log)
        info["load_seconds"] = round(time.time() - t0, 2)
        try:
            st = self.status()
            info["context_length"] = st.get("context_length")
            info["gguf_variant"] = st.get("gguf_variant")
            self.on_gpu = _share_on_gpu(st)
            if want and info["context_length"] and info["context_length"] != want:
                log(f"⚠ {model}: Studio loaded it with context {info['context_length']:,} instead of {want:,}")
        except httpx.HTTPError:
            pass
        return info

    def live(self, have: str = "") -> dict:
        """The numbers of Studio's own monitor page, for the answers we asked for and the computer it runs on."""
        try:
            answers = [self._progress(w, asked=i == 0 and w.id != have) for i, w in enumerate(list(self.writing.values()))]
            r = self.http.get(self.base + "/api/system", timeout=LIVE)
            return {"answers": answers, "computer": _computer(_dict(r.json()) if r.is_success else {}), "on_gpu": self.on_gpu}
        except (httpx.HTTPError, ValueError, RuntimeError) as e:       # RuntimeError: the run just ended and closed us
            logger.debug("No live numbers from Studio: %s", e)
            return {}

    def _progress(self, w: Writing, asked: bool) -> dict:
        r = self.http.get(f"{self.base}/api/inference/monitor/{w.ref}", params={"include_prompt": False}, timeout=LIVE) \
            if w.ref else None
        entry = _dict(r.json()) if r is not None and r.is_success else {}
        read = _dict(entry.get("prompt_progress"))
        question, pictures = _asked(w.messages) if asked else (None, None)
        return {"id": w.id, "question": question, "pictures": pictures,
                "text": whole("".join(w.content)), "thought": whole("".join(w.reasoning)),
                "tokens": _number(entry, "live_completion_tokens"),
                "speed": _number(entry, "live_tok_per_sec"), "read": _number(read, "total"),
                "read_speed": _number(entry, "prompt_tok_per_sec"), "context": _number(entry, "context_length")}

    def _cancel_load(self, model: str, load_id: str) -> None:
        try:
            self.http.post(self.base + "/v1/unload", json={"model_path": model, "cancel_load_request_id": load_id},
                           timeout=30)
        except httpx.HTTPError as e:
            logger.warning("Studio may still be loading %s: %s", model, e)

    def _cached_models(self) -> list[ModelInfo]:
        if not hasattr(self, "_models_cache"):
            try:
                self._models_cache = UnslothBackend.list_models(self)
            except (httpx.HTTPError, BackendError):
                self._models_cache = []
        return self._models_cache

    def _extra_body(self, item: Item, opts: GenOptions) -> dict:
        # Studio has tools of its own (Python, a terminal, web search) that run as you. `unsloth run` hands them to every model
        # unless a request says no.
        extra: dict = {"enable_tools": False, "top_k": 1 if opts.temperature == 0 else 20, "min_p": 0.0, "top_p": 1.0}
        if opts.native is not None:
            extra.update(opts.native)
        elif opts.thinking == "off":
            extra["enable_thinking"] = False
        elif opts.thinking != "default":
            extra["enable_thinking"] = True
        return extra

    def reasoning_caps(self, model: str) -> dict:
        try:
            st = self.status()
        except httpx.HTTPError:
            return {}
        if not st.get("active_model"):
            return {}
        return {k: st.get(k) for k in ("supports_reasoning", "reasoning_style", "reasoning_effort_levels",
                                       "reasoning_always_on") if k in st}


def _dict(x) -> dict:
    return x if isinstance(x, dict) else {}


def _number(d: dict, key: str) -> float | None:
    x = d.get(key)
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x >= 0 else None


def _asked(messages: list[dict]) -> tuple[str, list[str]]:
    """The last question: its text and its pictures, as the data: addresses they were sent as."""
    asked = next((m.get("content") for m in reversed(messages) if m.get("role") == "user"), "") or ""
    if not isinstance(asked, list):
        return str(asked), []
    return (" ".join(str(p.get("text") or "") for p in asked if p.get("type") == "text"),
            [p["image_url"]["url"] for p in asked if p.get("type") == "image_url"])


def _share_on_gpu(status: dict) -> float | None:
    gpu, rest = _number(status, "gpu_weights_mib"), _number(status, "host_weights_mib")
    return gpu / (gpu + rest) if gpu is not None and rest is not None and gpu + rest else None


def _computer(system: dict) -> dict:
    """How busy the computer is. Several graphics cards count as one: what they hold and use together."""
    cpu, memory, gpu = (_dict(system.get(k)) for k in ("cpu", "memory", "gpu"))
    cards = [c for c in gpu.get("devices") or [] if isinstance(c, dict)] if isinstance(gpu.get("devices"), list) else []

    def together(key: str, how=sum) -> float | None:
        known = [x for c in cards if (x := _number(c, key)) is not None]
        return how(known) if known else None
    total, free = _number(memory, "total_gb"), _number(memory, "available_gb")
    return {"cpu": _number(cpu, "usage_percent"), "threads": _number(cpu, "logical_count"),
            "ram_used": max(0, total - free) if total is not None and free is not None else None, "ram": total,
            "gpu": together("gpu_utilization_pct", lambda x: sum(x) / len(x)), "vram_used": together("vram_used_gb"),
            "vram": together("memory_total_gb"), "watts": together("power_draw_w"), "degrees": together("temperature_c", max)}


def _pick(d, *keys):
    if not isinstance(d, dict):
        return d
    return {k: d.get(k) for k in keys if k in d}
