"""Shared by the benchmarks: reading answers, sampling, multiple choice, downloads, running Python code."""
from __future__ import annotations

import random
import re
import textwrap
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from .. import sandbox, toolchains
from ..core import (
    ANSWER_INSTRUCTION,
    Benchmark,
    Grade,
    Item,
    ModelResponse,
    RunContext,
    extract_answer,
    same_text,
    states_answer,
    strip_thinking,
    user,
    without_brackets,
)
from ..datasets_dl import download

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------

def answer_text(resp: ModelResponse, tail: int = 2000, raw: bool = False) -> str:
    """The visible answer, or the last `tail` characters of the reasoning if the model never got further than that.

    raw: cut the reasoning as it came, without tidying it first. The length and this flag differ per benchmark only
    so that answers are still graded exactly as in older runs.
    """
    text = strip_thinking(resp.content)
    if not text and resp.reasoning:
        text = (resp.reasoning if raw else strip_thinking(resp.reasoning))[-tail:]
    return text


def final_text(resp: ModelResponse, tail: int = 2000, raw: bool = False) -> str:
    """answer_text for questions with one right answer. A model that was cut off before it gave one has no answer yet:
    the last option or number it happened to mention isn't it."""
    text = answer_text(resp, tail, raw)
    return "" if resp.finish_reason == "length" and not states_answer(text) else text


def compared(ok: bool, expected, answer: str) -> Grade:
    """Right or wrong, with both answers side by side."""
    return Grade(float(ok), f"expected {expected}, got {answer or '(nothing)'}", answer)


def approx_tokens(text: str) -> int:
    return len(text) // 4 + 16


# ---------------------------------------------------------------------------
# Sampling: the same seed always gives the same questions in the same order
# ---------------------------------------------------------------------------

def sample_indices(total: int, n: int | None, rng: random.Random) -> list[int]:
    idx = list(range(total))
    rng.shuffle(idx)
    return idx[:n]


def balanced_sample(rows: list[dict], by: str, n: int | None, rng: random.Random,
                    leave_out: Callable[[dict], bool] = lambda r: False) -> list[dict]:
    """Shuffle each group (rows with the same `by`), then take one from each group in turn. What's left out is dropped
    after the shuffle, so the other questions stay the same."""
    groups = defaultdict(list)
    for r in rows:
        groups[r[by]].append(r)
    pools = [groups[g] for g in sorted(groups)]
    for pool in pools:
        rng.shuffle(pool)
    pools = [[r for r in pool if not leave_out(r)] for pool in pools]
    out = [pool[depth] for depth in range(max(map(len, pools))) for pool in pools if depth < len(pool)]
    return out[:n]


# ---------------------------------------------------------------------------
# Multiple choice
# ---------------------------------------------------------------------------

MC_FORMAT = "Reply with the letter of the correct option, e.g. ANSWER: (A)"


def mc_block(options: list[str]) -> str:
    return "\n".join(f"({LETTERS[i]}) {o}" for i, o in enumerate(options))


def mc_prompt(question: str, options: list[str]) -> str:
    return f"{question}{mc_block(options)}\n\n{ANSWER_INSTRUCTION}\n{MC_FORMAT}"


def _plain(latex: str) -> str:
    return re.sub(r"\\(?:text|math)\w*\{([^{}]*)\}", r"\1", latex)


def pick_letter(text: str, options: list[str]) -> str:
    """The chosen option's letter, however it was written, or "". Without a letter, the option's text counts too."""
    letter = f"([A-{LETTERS[len(options) - 1]}])"
    ans = without_brackets(said := _plain(extract_answer(text)).strip("* \"'"))
    if re.fullmatch(rf"[(\[]{letter}[)\]](?:[\s,;/&]*(?:and|or)?\s*[(\[](?!\1){letter}[)\]])+[\s.]*", ans):
        return ""                         # "(B), (D), (F)" is no choice
    # "Option C", "Choice C: Paris", but not "Option C describes..."
    ans = re.sub(rf"^(?i:option|choice)\s+(?=[(\[]?(?i:{letter})(?:[)\].:]|\s+[-A-Z(]|\s*$))", "", ans)
    if m := re.fullmatch(rf"[(\[]?{letter}[)\]]?[.:]?", ans, re.I):
        return m[1].upper()
    same = [i for i, o in enumerate(options) if same_text(_plain(o), said) or same_text(_plain(o), ans)]
    if len(same) == 1:
        return LETTERS[same[0]]
    # Capitals only from here on; "I think" or "A few" is no choice, and neither is "A, C" or "A or C"
    m = (re.match(rf"(?![IA]\s+[a-z])[(\[]?{letter}[)\]]?"
                  rf"(?:[\s.):;\u2014-]|,(?!\s*(?:and\s+|or\s+)?[(\[]?{letter}\b)|$)", ans)      # "C. Paris", "C, because..."
         or re.search(rf"[(\[]{letter}[)\]]", ans))                                        # "I pick (C)"
    if m:
        return m[1]
    said = re.findall(rf"\b(?:answer|option|choice)\s*(?:is|:)?\s*\(?{letter}\)?(?=[\s.,)]|$)", strip_thinking(text))
    return said[-1] if said else ""       # the last one: a model may change its mind


def _option(options: list[str], letter: str) -> str:
    k = LETTERS.index(letter)
    return options[k].strip() if k < len(options) else ""


class MultipleChoice:
    """Mixed into the benchmarks whose items have meta["options"] and a letter as the expected answer."""

    def grade(self, item: Item, resp: ModelResponse, ctx: RunContext) -> Grade:
        gold = item.expected
        got = pick_letter(final_text(resp), item.meta["options"])
        if not got:
            return Grade(0.0, f"no option letter found (expected ({gold}))", "")
        options = item.meta["options"]
        # some questions list the right option twice, or have a second one that's just as right
        if got == gold or got == item.meta.get("also") or _option(options, got) == _option(options, gold) != "":
            return Grade(1.0, f"correct: ({got})", got)
        return Grade(0.0, f"expected ({gold}), got ({got})", got)


# ---------------------------------------------------------------------------
# Downloads
# ---------------------------------------------------------------------------

def need_language(lang: str, log: Callable[[str], None]) -> None:
    """Get ready to run a model's code. If that can't be done safely, the test is left out, not scored as wrong."""
    if problem := sandbox.problem():
        raise RuntimeError(f"code can't be run safely here: {problem}")
    toolchains.ensure(lang, log)


def hf(repo: str, commit: str, path: str) -> str:
    return f"https://huggingface.co/datasets/{repo}/resolve/{commit}/{path}"


def github(repo: str, commit: str, path: str) -> str:
    return f"https://raw.githubusercontent.com/{repo}/{commit}/{path}"


class DatasetBenchmark(Benchmark):
    source = "dataset"
    files: dict[str, tuple[str, str]] = {}   # local filename -> (address of one fixed version, sha256)
    lang = ""                                # the programming language the answers are in, if they are run
    _rows_cache: tuple[Path, list] | None = None

    def folder(self, ctx: RunContext) -> Path:
        return Path(ctx.data_dir) / "datasets" / self.key

    def fetch(self, ctx: RunContext) -> None:
        """Download what the questions need, the first time."""
        for name, (url, sha256) in self.files.items():
            download(url, self.folder(ctx) / name, sha256, lambda msg: ctx.log(f"{self.name}: {msg}"))

    def ensure_data(self, ctx: RunContext) -> None:
        if self.lang:
            need_language(self.lang, ctx.log)
        self.fetch(ctx)

    def rows(self, ctx: RunContext) -> list:
        folder = self.folder(ctx)
        if not self._rows_cache or self._rows_cache[0] != folder:
            self.fetch(ctx)
            self._rows_cache = folder, self.load(folder)
        return self._rows_cache[1]

    def load(self, folder: Path) -> list:
        raise NotImplementedError

    def item(self, item_id: str, prompt: str, expected=None, meta: dict | None = None) -> Item:
        return Item(id=item_id, messages=user(prompt), expected=expected, meta=meta or {},
                    max_tokens=self.default_max_tokens, context_tokens=approx_tokens(prompt))


# ---------------------------------------------------------------------------
# Python answers, checked by running them
# ---------------------------------------------------------------------------

_PASSED = "__ALL_TESTS_PASSED__"


def extract_code(text: str, entry_point: str | None = None) -> str:
    """Get the Python code out of a markdown answer. Prefers the block that defines entry_point."""
    blocks = re.findall(r"```(?:python|py|Python)?[ \t]*\n(.*?)```", text, re.S)
    if not blocks:
        # unterminated fence
        m = re.search(r"```(?:python|py)?[ \t]*\n(.*)", text, re.S)
        blocks = [m.group(1)] if m else [text]
    if entry_point:
        defining = [b for b in blocks if re.search(rf"def\s+{re.escape(entry_point)}\s*\(", b)]
        if defining:
            return max(defining, key=len)
    return max(blocks, key=len)


def check_solution(solution: str, tests: str, prelude: str = "", timeout: float = 20) -> tuple[bool, str]:
    """(all tests passed, the end of the output)."""
    program = "\n".join([prelude, solution, "", textwrap.dedent(tests), "", f"print('{_PASSED}')"])
    ok, out = sandbox.run_tests("python", program, timeout)
    return ok and _PASSED in out, out.replace(_PASSED, "").strip()


def last_line(out: str) -> str:
    return out.strip().splitlines()[-1] if out.strip() else ""


CODE_ONLY = ("Return the complete implementation in a single ```python code block (imports included). "
             "Don't include tests or example usage.")


def grade_python(text: str, tests: str, name: str | None = None, prelude: str = "") -> Grade:
    if "```" not in text and not re.search(r"^\s*(def|class|import|from)\s", text, re.M):
        return Grade(0.0, "no code in response")
    ok, out = check_solution(extract_code(text, name), tests, prelude)
    return Grade(float(ok), "all tests passed" if ok else f"tests failed: {last_line(out)[:200]}")
