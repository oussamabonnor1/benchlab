"""Clients for the model servers Bench Lab can test."""
from __future__ import annotations

import httpx

from ..config import BackendConfig
from .base import Backend, BackendError, GenOptions, KeyProblem, ModelInfo
from .ollama import OllamaBackend
from .openai import OpenAIBackend
from .unsloth import UnslothBackend

KINDS: dict[str, type[Backend]] = {b.kind: b for b in (UnslothBackend, OllamaBackend, OpenAIBackend)}

__all__ = ["KINDS", "Backend", "BackendError", "GenOptions", "KeyProblem", "ModelInfo", "make_backend", "trouble"]


def make_backend(cfg: BackendConfig) -> Backend:
    """Use it in a `with` block, or close() it when done."""
    return KINDS[cfg.kind](cfg)


def trouble(cfg: BackendConfig) -> tuple[str, str]:
    """Why this server can't be used right now, or "", and what's wrong with its API key, or "". Quick: it only says hello."""
    try:
        with make_backend(cfg) as be:
            be.ping()
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return f"{cfg.name} is offline.", ""
    except httpx.TransportError:
        return f"{cfg.name} isn't answering.", ""
    except KeyProblem as e:
        return str(e), e.what
    except (httpx.HTTPError, BackendError, ValueError) as e:
        return str(e) or type(e).__name__, ""
    return "", ""
