"""MultiPL-E: the HumanEval coding tasks translated to other languages, checked by really running the tests."""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from ..core import Grade, rng_for
from ..datasets_dl import read_parquet
from ..sandbox import run_tests
from .common import DatasetBenchmark, answer_text, hf, sample_indices

_FENCE = re.compile(r"```[ \t]*([\w+#-]*)[^\n]*\n(.*?)(?:```|\Z)", re.S)


def pick_code(text: str, wanted: str) -> str:
    """The code block that defines the function; if none does, the longest one."""
    blocks = [b for _, b in _FENCE.findall(text)] or [text]
    good = [b for b in blocks if re.search(wanted, b)]
    if len(good) == 1 or not good:
        return max(good or blocks, key=len)
    return good[-1] if len(good[-1]) > 0.6 * max(map(len, good)) else max(good, key=len)


def _drop_block(code: str, head: str) -> str:
    """Remove a top-level `head {...}` item (e.g. the model's own fn main), matching braces."""
    m = re.search(head, code, re.M)
    if not m:
        return code
    i = code.find("{", m.start())
    depth = 0
    for j in range(i, len(code)):
        depth += {"{": 1, "}": -1}.get(code[j], 0)
        if depth == 0:
            return code[: m.start()] + code[j + 1:]
    return code[: m.start()]


def program_js(row: dict, code: str, fn: str) -> str:
    if not re.search(rf"(function\*?\s+{fn}\b|\b{fn}\s*=)", code):
        code = row["prompt"] + code
    code = re.sub(r"^\s*(?:export\s+(?:default\s+)?)(?=function|const|let|async|class)", "", code, flags=re.M)
    code = re.sub(r"^\s*export\s*\{[^}]*\}.*$", "", code, flags=re.M)
    code = re.sub(r"^\s*export\s+default\s+\w+\s*;?\s*$", "", code, flags=re.M)
    code = re.sub(r"^\s*(?:const|let)(?=\s+assert\s*=)", "var", code, flags=re.M)     # the tests declare it as well
    tests = row["tests"].replace("const assert = require('node:assert');", "var assert = require('node:assert');")
    return code + "\n" + tests


def program_rs(row: dict, code: str, fn: str) -> str:
    if not re.search(rf"fn\s+{fn}\b", code):
        code = row["prompt"] + code + ("" if code.count("}") > code.count("{") else "\n}")
    code = _drop_block(code, r"^\s*(?:pub\s+)?fn\s+main\s*\(\s*\)")
    code = _drop_block(code, r"^\s*#\[cfg\(test\)\]\s*mod\s+\w+")
    uses = [u for u in re.findall(r"^use\s+[^;]+;", row["prompt"], re.M) if u not in code]
    return "\n".join(uses) + "\n" + code + "\n" + re.sub(r"^\s*\}", "", row["tests"], count=1)


_GO_COMMENT = r"//[^\n]*|/\*.*?\*/"
# *+ never goes back over what it matched: an import block cut off halfway would take forever
_GO_IMPORT = re.compile(rf"""(?:^|;)[ \t]*import\s*(?:\(((?:"[^"]*"|{_GO_COMMENT}|[^")/])*+)\)|((?:[\w.]+\s+)?"[^"\n]+"))""",
                        re.S | re.M)


def program_go(row: dict, code: str, fn: str) -> str:
    if not re.search(rf"func\s+{fn}\b", code):
        code = row["prompt"][row["prompt"].find("func "):] + code + ("" if code.count("}") > code.count("{") else "\n}")
    specs = "\n".join(many or one for many, one in _GO_IMPORT.findall(code))
    aliases = {path: name for name, path in re.findall(r'([\w.]*)\s*"([^"\n]+)"', re.sub(_GO_COMMENT, "", specs))}
    code = re.sub(r"^\s*package\s+\w+", "", _GO_IMPORT.sub("", code), flags=re.M)
    code = _drop_block(code, r"^func\s+main\s*\(\s*\)")
    # an import that only the dropped main() used would stop Go from compiling
    used = [i for i in sorted({*aliases, "testing", "fmt"})
            if i in ("testing", "fmt") or aliases.get(i) in ("_", ".")
            or re.search(rf"\b{re.escape(aliases.get(i) or re.sub(r'/v\d+$', '', i).split('/')[-1])}\.", code)]
    block = "\n".join(f'    {aliases[i] + " " if aliases.get(i) else ""}"{i}"' for i in used)
    pkg = re.search(r"package\s+\w+", row["prompt"]).group(0)
    return f"{pkg}\n\nimport (\n{block}\n)\n{code}\n{row['tests']}"


def program_elixir(row: dict, code: str, fn: str) -> str:
    bridge = re.search(r"^\s*def candidate\(.*$", row["prompt"], re.M).group(0)
    if not re.search(rf"defp?\s+{re.escape(fn)}", code):
        code = row["prompt"] + code
    if not re.search(r"^\s*defmodule\s", code, re.M):
        code = f"defmodule HumanEval do\n{code}\nend"
    m = re.search(r"defmodule\s+HumanEval\s+do", code)
    if not m:                                    # another module name: rename the one holding the function
        code = re.sub(r"defmodule\s+[\w.]+\s+do", "defmodule HumanEval do", code, count=1)
        m = re.search(r"defmodule\s+HumanEval\s+do", code)
    if not re.search(r"def\s+candidate\b", code):
        code = code[: m.end()] + "\n" + bridge + code[m.end():]
    return code + "\n" + row["tests"]


class _MultiPLE(DatasetBenchmark):
    category = "coding"
    reference = ("Cassano et al., 'MultiPL-E: A Scalable and Polyglot Approach to Benchmarking Neural Code Generation' "
                 "(2023)")
    default_max_tokens = 1536
    label = ""
    fence = ""
    build: Callable[[dict, str, str], str]      # (dataset row, the model's code, function name) -> whole program

    def __init_subclass__(cls, sha256: str, **kw):
        cls.name = f"{cls.label} (MultiPL-E)"
        cls.description = f"HumanEval tasks in {cls.label}."
        cls.files = {f"humaneval-{cls.lang}.parquet": (hf("nuprl/MultiPL-E", "28441b6024e71d4a1c1c0f6bf171c935cd5a43f2",
                                                          f"humaneval-{cls.lang}/test-00000-of-00001.parquet"), sha256)}
        super().__init_subclass__(**kw)

    def folder(self, ctx):
        return Path(ctx.data_dir) / "datasets" / "multipl_e"

    def load(self, folder):
        rows = read_parquet(folder / f"humaneval-{self.lang}.parquet")
        for row in rows:
            # any_int(3, 4, 7) must be true and any_int(3.0, 4, 7) false, which only Python and Elixir can tell apart
            if row["name"] == "HumanEval_92_any_int" and self.lang != "elixir":
                row["tests"] = re.sub(r"(?m)^.*candidate\(3\.0, 4(\.0)?, 7(\.0)?\).*false.*\n", "", row["tests"])
        return rows

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        keep = " Keep the module name HumanEval." if self.lang == "elixir" else ""
        out = []
        for i in sample_indices(len(rows), n, rng_for("multipl_e", seed)):   # same tasks order in each language
            prompt = (f"Complete the following {self.label} function.\n\n"
                      f"```{self.fence}\n{rows[i]['prompt'].rstrip()}\n```\n\n"
                      f"Return the complete code, including any imports, in a single ```{self.fence} code block.{keep} "
                      "No example usage and no tests. Use only the standard library.")
            out.append(self.item(rows[i]["name"], prompt, meta={"index": i}))
        return out

    def grade(self, item, resp, ctx):
        row = self.rows(ctx)[item.meta["index"]]
        fn = re.sub(r"^HumanEval_\d+_", "", row["name"])
        text = answer_text(resp)
        if not text:
            return Grade(0.0, "empty response")
        code = pick_code(text, rf"\b{re.escape(fn)}\b")
        ok, out = run_tests(self.lang, self.build(row, code, fn))
        if ok:
            return Grade(1.0, "passed all tests", code[:4000])
        if "\n  1) test" in out:          # Elixir: skip the compiler warnings, show the failed check
            out = out[out.index("\n  1) test"):]
        tail = "\n".join(x for x in out.strip().splitlines() if x.strip())[-700:]
        return Grade(0.0, f"failed: {tail}", code[:4000])


class CodeElixir(_MultiPLE, sha256="aa9cfa090acd4657ec782efbc15494f7644f92a7ee691a1d5692ee3bd8148fd0"):
    key = "code_elixir"
    label = "Elixir"
    lang = "elixir"
    fence = "elixir"
    max_items = 161
    build = staticmethod(program_elixir)


class CodeRust(_MultiPLE, sha256="92dba15e4da4deb4dbae5e15ce1712c95ec5a63c3ead69886271470309d9d314"):
    key = "code_rust"
    label = "Rust"
    lang = "rs"
    fence = "rust"
    max_items = 156
    build = staticmethod(program_rs)


class CodeGo(_MultiPLE, sha256="0ea500a7b7a05e80d42512d77a9a8362ba3372d1792a19cd5da79818aa0bb5a2"):
    key = "code_go"
    label = "Go"
    lang = "go"
    fence = "go"
    max_items = 154
    build = staticmethod(program_go)


class CodeJS(_MultiPLE, sha256="037debd61e3e98ee9da684054ef522d45200ce622ae36b2fab3bbb27769fa51d"):
    key = "code_js"
    label = "JavaScript"
    lang = "js"
    fence = "javascript"
    max_items = 161
    build = staticmethod(program_js)
