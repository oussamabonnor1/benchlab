"""What every model server client has in common. Answers are streamed, so the time to the first word can be measured."""
from __future__ import annotations

import base64
import logging
import math
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

from .. import hardware
from ..config import BackendConfig
from ..core import Item, ModelResponse, whole

logger = logging.getLogger(__name__)
_TEST_PICTURE = Path(__file__).parent.parent / "static" / "vision-check.png"
# Generous: slow models with thinking on can take minutes for one answer.
REQUEST_TIMEOUT = httpx.Timeout(connect=10, read=900, write=60, pool=60)
# From WSL, a program that's off on Windows doesn't refuse: it just never answers. One that's on does so at once.
HELLO = httpx.Timeout(10, connect=3)


LIVE = httpx.Timeout(5, connect=2)       # for numbers that are old a second later


def a_dict(x) -> dict:
    return x if isinstance(x, dict) else {}


def a_number(d: dict, key: str) -> float | None:
    x = d.get(key)
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x >= 0 else None


def tokens(x) -> int:
    """A token count from a server. Anything that isn't one (a text, NaN, a huge number) counts as not given."""
    return int(x) if isinstance(x, (int, float)) and 0 < x < 1e9 else 0


def context_text(n) -> str:
    return f"{tokens(n) // 1024}k ctx" if tokens(n) >= 1024 else ""


_QUANT = re.compile(r"(?<![a-z0-9])(?:"
                    r"(?:UD-)?I?Q\d+(?:_[a-z0-9]+)*|(?:MX|NV)FP\d+|BF16|"
                    r"\d+(?:\.\d+)?bpw|FP?(?:8|16|32)|AWQ|GPTQ|INT[48]|\d-?bit)(?![a-z0-9])",
                    re.I)


def quant_in(name: str) -> str:
    """The compression a model's name mentions: "Q4_K_M" in "gemma-4-12b-Q4_K_M.gguf"."""
    if re.search(r"nemochonk.*\bultra$", name, re.I):
        return "MXFP4"          # what Strata's catalogue says about its own pack, whose name doesn't
    last = (_QUANT.findall(name) or [""])[-1]
    return last.lower() if last.lower().endswith(("bit", "bpw")) else last.upper()


def patient(seconds: float) -> httpx.Timeout:
    """Time to answer, but not to be found: a server that's off should be noticed quickly."""
    return httpx.Timeout(seconds, connect=10)


@dataclass
class ModelInfo:
    id: str
    backend: str
    label: str = ""
    params: str = ""
    quant: str = ""
    size_bytes: int = 0
    loaded: bool = False
    capabilities: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GenOptions:
    thinking: str = "off"       # effort: off | low | medium | high (older runs: on | default)
    thinking_budget: int = 4096  # extra tokens allowed for thinking at this effort
    off_room: int = 0            # extra room at Off, for models that think anyway
    native: dict | None = None   # reasoning fields for this model at this effort (None = plain on/off switch)
    native_off: dict | None = None  # the same for Off (used when forcing an answer)
    temperature: float = 0.0
    seed: int = 1234


class BackendError(RuntimeError):
    pass


class KeyProblem(BackendError):
    """The server is there, but not with this API key. what: "missing", "refused" or "limited" (it may not load models)."""
    def __init__(self, name: str, what: str):
        self.what = what
        super().__init__({"missing": f"{name} needs an API key.", "refused": f"{name} refused the API key.",
                          "limited": f"{name} needs an API key with Full access, to load models."}[what])


@dataclass
class Writing:
    """An answer in progress. The lists grow as it comes in."""
    messages: list[dict]
    content: list[str]
    reasoning: list[str]
    context: int | None = None      # how much the model can read at once
    began: float | None = None      # when its first piece came in
    ref: str = ""       # the server's own name for the request
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def progress(self, asked: bool) -> dict:
        """How it's going, from what came in. The tokens are a good guess: most servers send them one by one, and a
        token is about 4 letters where they don't. asked: with the question."""
        question, pictures = last_question(self.messages)
        text, thought = "".join(self.content), "".join(self.reasoning)
        n = max(len(self.content) + len(self.reasoning), (len(text) + len(thought)) // 4)
        seconds = time.time() - self.began if self.began else 0
        return {"id": self.id, "question": question if asked else None, "pictures": pictures if asked else None,
                "text": whole(text), "thought": whole(thought), "tokens": n or None,
                "speed": n / seconds if n and seconds > 0.5 else None,
                "read": None if pictures else sum(len(str(m.get("content") or "")) for m in self.messages) // 4 or None,
                "read_speed": None, "context": self.context}


def last_question(messages: list[dict]) -> tuple[str, list[str]]:
    """Its text and its pictures, as the data: addresses they were sent as."""
    asked = next((m for m in reversed(messages) if m.get("role") == "user"), {})
    content = asked.get("content") or ""
    if not isinstance(content, list):       # Ollama has the pictures apart
        return str(content), [f"data:image/png;base64,{p}" for p in asked.get("images") or []]
    return (" ".join(str(p.get("text") or "") for p in content if p.get("type") == "text"),
            [p["image_url"]["url"] for p in content if p.get("type") == "image_url"])


class Backend:
    kind = "base"

    def __init__(self, cfg: BackendConfig):
        self.cfg = cfg
        self.base = cfg.base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        # trust_env: a proxy set for this computer would otherwise get the requests, and the API key with them
        self.http = httpx.Client(timeout=REQUEST_TIMEOUT, headers=headers, trust_env=False)
        self.writing: dict[int, Writing] = {}       # the answers being written, by thread

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> Backend:
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def check(self, r: httpx.Response) -> None:
        """Says so when an answer is a refusal of the API key, or any other error."""
        if r.status_code in (401, 403):
            raise KeyProblem(self.cfg.name, "refused" if self.cfg.api_key else "missing")
        r.raise_for_status()

    # -- discovery -----------------------------------------------------------
    def ping(self) -> dict:
        raise NotImplementedError

    def list_models(self, refresh: bool = False) -> list[ModelInfo]:
        raise NotImplementedError

    # -- lifecycle -----------------------------------------------------------
    def prepare(self, model: str, log=print, context: int = 0, cancel=None) -> dict:
        """Make sure `model` is loaded and warm. Returns info such as load time."""
        t0 = time.time()
        r = self.chat(model, Item(id="warmup", messages=[{"role": "user", "content": "Say OK."}], max_tokens=8),
                      GenOptions(thinking="off"))
        if r.error:
            raise BackendError(f"Warm-up request failed: {r.error}")
        return {"load_seconds": round(time.time() - t0, 2)}

    def release(self, model: str) -> None:
        pass

    def memory_info(self, model: str) -> dict:
        return {}

    def reasoning_caps(self, model: str) -> dict:
        """How the loaded model's thinking is controlled, if the server says (see effort.py)."""
        return {}

    def can_see(self, model: str) -> bool:
        """Can the loaded model read pictures? Default: send it a small one and see whether the server takes it. Asked twice,
        as a passing problem would cost the model its Vision score."""
        ask = Item(id="see", messages=[{"role": "user", "content": "What colour is this? One word."}], max_tokens=8,
                   images=[str(_TEST_PICTURE)])
        for _ in range(2):
            error = self.chat(model, ask, GenOptions(thinking="off")).error
            if not error:
                return True
        if error.startswith("Connect"):      # the server is gone, which says nothing about the model
            raise BackendError(error)
        return False

    def can_use_tools(self, model: str) -> bool:
        """Ollama, for one, refuses every question that comes with tools when the model wasn't made for them."""
        tool = {"type": "function", "function": {"name": "get_time", "description": "The time now",
                                                 "parameters": {"type": "object", "properties": {}}}}
        r = self.chat(model, Item(id="tools", messages=[{"role": "user", "content": "Say OK."}], max_tokens=8, tools=[tool]),
                      GenOptions(thinking="off"))
        return "tool" not in r.error.lower()

    def live(self, have: str = "") -> dict:
        """This moment: the answers being written, and how busy the computer is, if the server runs on this one.
        have: the id of the answer whose question the page already has (one can be a whole book)."""
        answers = [w.progress(asked=i == 0 and w.id != have) for i, w in enumerate(list(self.writing.values()))]
        return {"answers": answers, "computer": self.computer(), "on_gpu": None, "guessed": True}

    def computer(self) -> dict:
        """How busy the server's computer is, if that is this one."""
        return hardware.usage.read() if hardware.is_here(self.base) else {}

    # -- inference -----------------------------------------------------------
    def chat(self, model: str, item: Item, opts: GenOptions) -> ModelResponse:
        raise NotImplementedError

    @staticmethod
    def _budget(item: Item, opts: GenOptions) -> int:
        if opts.thinking == "off":
            return item.max_tokens + opts.off_room
        return item.max_tokens + opts.thinking_budget


def split_thinking(content: str, reasoning: str) -> tuple[str, str]:
    """(answer, thinking). Some servers leave the thinking in the answer, often without its opening tag."""
    before, tag, after = content.partition("</think>")
    if tag:
        return after, reasoning + before.replace("<think>", "")
    before, _, after = content.partition("<think>")       # cut off while thinking
    return before, reasoning + after


def b64(path: str) -> str:
    return base64.b64encode(Path(path).read_bytes()).decode()
