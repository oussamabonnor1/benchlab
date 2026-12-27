"""Core types shared by benchmarks, backends and the runner."""
from __future__ import annotations

import math
import random
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass
class Item:
    """One prompt to send to a model, plus whatever the grader needs."""
    id: str
    messages: list[dict]
    expected: Any = None
    meta: dict = field(default_factory=dict)
    max_tokens: int = 1024          # budget for the visible answer (thinking budget is added on top)
    tools: list[dict] | None = None  # OpenAI-style tool definitions
    context_tokens: int = 0          # approx prompt size, so backends can size the context window
    images: list[str] = field(default_factory=list)  # picture files sent along with the last user message


@dataclass
class ModelResponse:
    content: str = ""
    reasoning: str = ""
    tool_calls: list[dict] = field(default_factory=list)  # [{"name":..., "arguments": {...}}]
    prompt_tokens: int = 0
    completion_tokens: int = 0
    ttft: float | None = None        # seconds to first streamed token (thinking or answer)
    total_time: float = 0.0          # seconds, wall clock
    finish_reason: str = ""
    error: str = ""


@dataclass
class Grade:
    score: float            # 0.0 .. 1.0 (partial credit allowed)
    detail: str = ""        # human readable explanation shown in the UI
    extracted: str = ""     # what we parsed out of the answer
    files: dict[str, bytes] = field(default_factory=dict)  # kept next to the results, e.g. {"png": screenshot}


# ---------------------------------------------------------------------------
# Benchmark base class + registry
# ---------------------------------------------------------------------------

CATEGORIES = {
    "coding": "Coding",
    "math": "Math",
    "reasoning": "Reasoning & logic",
    "knowledge": "Knowledge & trivia",
    "instructions": "Instruction following",
    "writing": "Writing & summarising",
    "structured": "Structured output & tools",
    "longctx": "Long context",
    "vision": "Vision",
    "threed": "3D",
}

REGISTRY: dict[str, Benchmark] = {}


@dataclass(frozen=True)
class Retired:
    """A benchmark that's gone, kept by name so runs that used it still read well."""
    name: str
    category: str
    replaced_by: str


RETIRED = {
    "word_problems": Retired("Math word problems (fresh)", "math", "gsm_plus"),
    "ifeval_lite": Retired("Instruction following", "instructions", "ifeval"),
    "tool_calls": Retired("Tool / function calling", "structured", "bfcl"),
    "needle": Retired("Long-context retrieval", "longctx", "ruler"),
    "faithful_summary": Retired("Faithful summaries", "writing", "faitheval"),
}


class Benchmark:
    key: ClassVar[str]
    name: ClassVar[str]
    category: ClassVar[str]
    description: ClassVar[str]
    source: ClassVar[str] = "procedural"  # procedural | curated | dataset
    reference: ClassVar[str] = ""          # citation / inspiration
    default_max_tokens: ClassVar[int] = 1024
    max_items: ClassVar[int | None] = None  # cap for finite sets (None = unlimited / generated)
    needs_vision: ClassVar[bool] = False    # only for models that can read pictures; others skip it, with no score
    needs_tools: ClassVar[bool] = False     # the same for models that can call tools

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if getattr(cls, "key", None):
            REGISTRY[cls.key] = cls()

    # Subclasses implement these -------------------------------------------------
    def items(self, n: int, seed: int, ctx: RunContext) -> list[Item]:
        raise NotImplementedError

    def grade(self, item: Item, resp: ModelResponse, ctx: RunContext) -> Grade:
        raise NotImplementedError

    def checks(self, item_id: str, detail: str) -> list[tuple[str, bool]]:
        """What was checked and whether it was right, read back from a saved grade. Only where there are several checks."""
        return []

    def fields(self, item_id: str, prompt: str, response: str) -> list[tuple[str, str, str, bool]]:
        """(name, correct, the model's, whether it's right) of each part of a saved answer. Only where it has several parts."""
        return []

    def ensure_data(self, ctx: RunContext) -> None:
        """Get ready what a run needs (files, languages, a browser). RuntimeError says why it can't."""

    def info(self) -> dict:
        return {
            "key": self.key, "name": self.name, "category": self.category,
            "category_name": CATEGORIES[self.category], "description": self.description,
            "source": self.source, "reference": self.reference, "max_items": self.max_items,
            "needs_vision": self.needs_vision, "needs_tools": self.needs_tools,
        }


@dataclass
class RunContext:
    data_dir: Path
    profile: dict
    thinking: str = "off"   # off | low | medium | high
    log: Callable[[str], None] = field(default=lambda _msg: None)   # told about downloads


# ---------------------------------------------------------------------------
# Answer extraction helpers
# ---------------------------------------------------------------------------

ANSWER_INSTRUCTION = (
    "Think it through if you need to, then finish with a final line of the form\n"
    "ANSWER: <your answer>"
)

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
# What follows the word "answer": it may be bold, and the value may be on the next line or in a LaTeX block of its own
ANSWER_VALUE = r"[*_\s]*[:：][*_\s]*(?:(?:\$\$|\\\[)\s*)?(.+)"
_ANSWER_RE = re.compile(r"(?:final\s+)?answer" + ANSWER_VALUE, re.I)


def duration(seconds: float) -> str:
    """"9m 5s", "42 min", "7h 31m", "1d 12h", "54 days", like fmtDur on the pages."""
    s = round(seconds)
    two = lambda n, unit, small, small_unit: f"{n}{unit}" + (f" {small}{small_unit}" if small else "")  # noqa: E731
    if s < 60:
        return f"{s}s"
    if s < 600:
        return f"{s // 60}m {s % 60}s"
    minutes, hours = round(s / 60), round(s / 3600)
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 1440:
        return two(minutes // 60, "h", minutes % 60, "m")
    return two(hours // 24, "d", hours % 24, "h") if hours < 240 else f"{round(s / 86400):,} days"


def strip_thinking(text: str) -> str:
    text = _THINK_RE.sub("", text or "")
    # unterminated <think> (ran out of tokens while thinking)
    if "<think>" in text.lower():
        text = text[: text.lower().index("<think>")]
    return text.strip()


def whole(s: str) -> str:
    """Without half characters: a model can write one, but nothing can save or show it. Two halves become the one they make."""
    return s.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def clean_md(s: str) -> str:
    s = s.strip()
    s = s.strip("*_` \t\r\n")
    s = s.replace("**", "").replace("__", "")
    s = re.sub(r"^\\[(\[]\s*|\s*\\[)\]]$", "", s)      # \( \) and \[ \]
    s = re.sub(r"\\boxed\{(.*)\}", r"\1", s)
    s = s.strip().strip("$").strip()
    s = s.rstrip(".").strip()
    return s


def without_brackets(s: str) -> str:
    """"ANSWER: <B>", copied from "ANSWER: <your answer>". Only for answers that can't be <nav> or < [ ] > themselves."""
    return re.sub(r"^\s*<([^<>]+)>\s*$", r"\1", s)


def extract_answer(text: str) -> str:
    """Pull the final answer out of a free-form response."""
    text = strip_thinking(text)
    matches = _ANSWER_RE.findall(text)
    if matches:
        last = matches[-1].splitlines()[0]
        while again := _ANSWER_RE.search(last):       # "I must end with ANSWER: <answer>.ANSWER: 42"
            last = again[1]
        return clean_md(last)
    boxed = re.findall(r"\\boxed\{((?:[^{}]|\{[^{}]*\})*)\}", text)
    if boxed:
        return clean_md(boxed[-1])
    bold = re.findall(r"\*\*(.+?)\*\*", text)
    if bold:
        return clean_md(bold[-1])
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return clean_md(lines[-1]) if lines else ""


def states_answer(text: str) -> bool:
    """Whether it says "answer: ..." or boxes one."""
    return bool(_ANSWER_RE.search(text) or "\\boxed{" in text)


def normalize_text(s: str) -> str:
    """Letters and digits of any script, without case, accents, most punctuation and articles."""
    s = re.sub(r"[\u0300-\u036f]", "", unicodedata.normalize("NFKD", s).casefold())
    s = re.sub(r"[\u2018\u2019]", "'", s)
    s = re.sub(r"[\u2010-\u2013\u2212]", "-", s)
    s = "".join(c if c in "'.-+#" or unicodedata.category(c)[0] in "LMN" else " " for c in s)
    s = re.sub(r"(?<![\w+#])[+#]+", " ", s)       # C++ and C# keep theirs, #1 and +5 don't
    s = " ".join(s.split())
    return re.sub(r"\b(the|a|an) ", "", s).strip(" .")      # not the last word: hepatitis A isn't hepatitis B


def same_text(a: str, b: str) -> bool:
    """Equal once normalized. Text of symbols only ("≤") is compared as it is, and no text at all equals nothing."""
    if re.findall(r"[<>≤≥≠]", a) != re.findall(r"[<>≤≥≠]", b):       # x < 3 isn't x > 3
        return False
    x, y = normalize_text(a), normalize_text(b)
    return x == y if x and y else a.strip() == b.strip() != ""


_NUM_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?|-?\.\d+")


def parse_number(s: str) -> float | None:
    if s is None:
        return None
    s = re.sub(r"[$€£%]", "", without_brackets(s)).replace("−", "-")
    s = re.sub(r"(?<=\d)(?:\{,\}|\\[,!])(?=\d)", "", s)      # 25{,}144 and 25\,144 are LaTeX for 25,144
    s = re.sub(r"\\(?:text|mathrm)\{[^}]*\}", "", s)
    spaced = r"(?<![\d.,])-?\d{1,3}(?:[%s]\d{3})+(?![\d,])"      # 1 903 521, as many countries write it
    s = re.sub(spaced % "\u00a0\u202f\u2009", lambda m: re.sub(r"\s", "", m[0]), s)
    if re.fullmatch(r"\s*" + spaced % " " + r"(?:\.\d+)?[\s.]*", s):      # plain spaces also part one number from the next
        s = s.replace(" ", "")
    before = re.sub(r"\s*\([^()]*\)[\s.]*$", "", s)        # "46 (23 pairs)" is 46, but "(46)" is 46 too
    if re.search(r"\d", before):
        s = before
    s = re.sub(r"(?<=\d)\s*(?=\\[dt]?frac\{\d+\}\{\d+\})", " ", s)      # 2\frac{1}{2} is two and a half
    s = re.sub(r"\\[dt]?frac\{(\d+)\}\{(\d+)\}", r"\1/\2", s)
    frac = re.fullmatch(r"\s*(-?\d+)\s*/\s*(\d+)(?:\s+[a-zA-Z][a-zA-Z\s]*)?[\s.]*", s)      # "1/2 cup" too
    if frac and int(frac.group(2)):
        return int(frac.group(1)) / int(frac.group(2))
    mixed = re.fullmatch(r"\s*(-?)(\d+)\s+([1-9]\d*)\s*/\s*(\d+)(?:\s+[a-zA-Z][a-zA-Z\s]*)?[\s.]*", s)      # "2 1/2 cups"
    if mixed and int(mixed[3]) < int(mixed[4]):
        return (-1 if mixed[1] else 1) * (int(mixed[2]) + int(mixed[3]) / int(mixed[4]))
    nums = _NUM_RE.findall(s)
    if not nums:
        return None
    n = float(nums[-1].replace(",", ""))
    return n if math.isfinite(n) else None


def numbers_equal(a: float | None, b: float | None, rel: float = 1e-6) -> bool:
    if a is None or b is None:
        return False
    return math.isclose(a, b, rel_tol=rel, abs_tol=1e-9)


def rng_for(key: str, seed: int) -> random.Random:
    return random.Random(f"{key}:{seed}")


def user(content: str, system: str | None = None) -> list[dict]:
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": content})
    return msgs


def wilson_interval(passed: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a pass-rate. Tells you when a gap between models is just noise."""
    if n == 0:
        return (0.0, 0.0)
    p = passed / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))
