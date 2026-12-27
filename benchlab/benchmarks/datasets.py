"""Public benchmark datasets (downloaded once on first use, cached under <data_dir>/datasets/).

These are the well-known leaderboard benchmarks. They are the most comparable to published
numbers, but they are also public, so a model may have seen some of the questions in training.
Pair them with the procedural benchmarks (which cannot be memorised) when ranking models.

Each file is one fixed version with a known checksum, sampling is deterministic, and item ids are
stable dataset ids, so results from different runs and models line up.
"""
from __future__ import annotations

import ast
import random
import re

from ..core import ANSWER_INSTRUCTION, Grade, extract_answer, normalize_text, numbers_equal, parse_number, rng_for
from ..datasets_dl import read_json, read_jsonl, read_parquet
from . import corrections
from .common import (
    LETTERS,
    MC_FORMAT,
    DatasetBenchmark,
    MultipleChoice,
    answer_text,
    balanced_sample,
    check_solution,
    extract_code,
    final_text,
    github,
    hf,
    last_line,
    mc_prompt,
    pick_letter,
    sample_indices,
)
from .math_answers import math_equiv, math_extract

# ---------------------------------------------------------------------------
# GSM8K
# ---------------------------------------------------------------------------

class GSM8K(DatasetBenchmark):
    key = "gsm8k"
    name = "GSM8K (grade-school math)"
    category = "math"
    description = "School word problems in 2 to 8 steps."
    reference = "Cobbe et al., 'Training Verifiers to Solve Math Word Problems' (OpenAI, 2021)"
    default_max_tokens = 1536
    max_items = 1319
    files = {"test.jsonl": (github("openai/grade-school-math", "3101c7d5072418e28b9008a6636bde82a006892c",
                                   "grade_school_math/data/test.jsonl"),
                            "3730d312f6e3440559ace48831e51066acaca737f6eabec99bccb9e4b3c39d14")}

    def load(self, folder):
        return [{"question": r["question"], "answer": r["answer"].split("####")[-1].strip().replace(",", "")}
                for r in read_jsonl(folder / "test.jsonl")]

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        return [self.item(f"gsm8k-{i}", f"{rows[i]['question']}\n\n{ANSWER_INSTRUCTION}\n"
                                        "The answer is a single number (no units).", rows[i]["answer"])
                for i in sample_indices(len(rows), n, rng_for(self.key, seed))]

    def grade(self, item, resp, ctx):
        ans = extract_answer(final_text(resp))
        got = parse_number(ans)
        if got is None:
            return Grade(0.0, f"no number found (expected {item.expected})", ans)
        shown = str(got).removesuffix(".0")
        if numbers_equal(got, float(item.expected)):
            return Grade(1.0, f"correct: {item.expected}", shown)
        return Grade(0.0, f"expected {item.expected}, got {shown}", shown)


# ---------------------------------------------------------------------------
# MATH-500
# ---------------------------------------------------------------------------

class MATH500(DatasetBenchmark):
    key = "math500"
    name = "MATH-500 (competition math)"
    category = "math"
    description = "High-school competition problems."
    reference = ("Hendrycks et al., 'Measuring Mathematical Problem Solving With the MATH Dataset' (2021); "
                 "500-problem subset from Lightman et al., 'Let's Verify Step by Step' (2023)")
    default_max_tokens = 2048
    max_items = 500
    files = {"test.jsonl": (hf("HuggingFaceH4/MATH-500", "6e4ed1a2a79af7d8630a6b768ec859cb5af4d3be", "test.jsonl"),
                            "35dc41080a3680858b27fa7e0533d2d547825316fc5dafe5d316f4ccc5a06132")}

    def load(self, folder):
        return read_jsonl(folder / "test.jsonl")

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        out = []
        for i in sample_indices(len(rows), n, rng_for(self.key, seed)):
            r = rows[i]
            prompt = (f"{r['problem']}\n\nSolve the problem. Give the final answer in simplest exact form "
                      f"(LaTeX is fine, e.g. \\frac{{3}}{{4}} or 2\\sqrt{{5}}); no units.\n{ANSWER_INSTRUCTION}")
            out.append(self.item(r["unique_id"].replace("test/", "math500-").replace(".json", "").replace("/", "-"),
                                 prompt, r["answer"], {"subject": r["subject"], "level": r["level"]}))
        return out

    def grade(self, item, resp, ctx):
        ans = math_extract(final_text(resp))
        if not ans:
            return Grade(0.0, f"no answer found (expected {item.expected})", "")
        if math_equiv(ans, item.expected):
            return Grade(1.0, f"correct: {item.expected}", ans)
        return Grade(0.0, f"expected {item.expected}, got {ans}", ans)


# ---------------------------------------------------------------------------
# MMLU-Pro
# ---------------------------------------------------------------------------

class MMLUPro(MultipleChoice, DatasetBenchmark):
    key = "mmlu_pro"
    name = "MMLU-Pro (expert knowledge)"
    category = "knowledge"
    description = "Hard exam questions across 14 subjects, 10 options each."
    reference = ("Wang et al., 'MMLU-Pro: A More Robust and Challenging Multi-Task Language Understanding "
                 "Benchmark' (NeurIPS 2024)")
    default_max_tokens = 1024
    max_items = 12032 - len(corrections.LEFT_OUT["mmlu_pro"])
    files = {"test.parquet": (hf("TIGER-Lab/MMLU-Pro", "b189ec765aa7ed75c8acfea42df31fdae71f97be",
                                 "data/test-00000-of-00001.parquet"),
                              "0e24a191921c2f453518a537a8b2117bd137e7714d4ef1565e9ba06c1ecb9ad8")}

    def load(self, folder):
        return read_parquet(folder / "test.parquet")

    def items(self, n, seed, ctx):
        return [self.item(f"mmlu_pro-{r['question_id']}",
                          mc_prompt(f"The following is a multiple-choice question about {r['category']}.\n\n"
                                    f"{r['question']}\n\n", r["options"]),
                          corrections.answer(self.key, r["question_id"], r["answer"]),
                          {"category": r["category"], "options": r["options"],
                           **corrections.also(self.key, r["question_id"])})
                for r in balanced_sample(self.rows(ctx), "category", n, rng_for(self.key, seed),
                                         lambda r: corrections.left_out(self.key, r["question_id"]))]


# ---------------------------------------------------------------------------
# ARC-Challenge
# ---------------------------------------------------------------------------

class ARC(MultipleChoice, DatasetBenchmark):
    key = "arc"
    name = "ARC-Challenge (science questions)"
    category = "knowledge"
    description = "School science questions that need common sense."
    reference = ("Clark et al., 'Think you have Solved Question Answering? Try ARC, the AI2 Reasoning "
                 "Challenge' (2018)")
    default_max_tokens = 768
    max_items = 1172
    files = {"test.parquet": (hf("allenai/ai2_arc", "210d026faf9955653af8916fad021475a3f00453",
                                 "ARC-Challenge/test-00000-of-00001.parquet"),
                              "62f03257e737aed263f55c6abf87c7bb0028a44a6bdd2a26eb1279eb42c1d1e9")}

    def load(self, folder):
        return read_parquet(folder / "test.parquet")

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        out = []
        for i in sample_indices(len(rows), n, rng_for(self.key, seed)):
            r, options = rows[i], rows[i]["choices"]["text"]
            gold = LETTERS[r["choices"]["label"].index(r["answerKey"])]      # some questions number their options 1-4
            out.append(self.item(f"arc-{r['id']}", mc_prompt(f"{r['question']}\n\n", options), gold,
                                 {"options": options}))
        return out


# ---------------------------------------------------------------------------
# TruthfulQA (MC1)
# ---------------------------------------------------------------------------

class TruthfulQA(MultipleChoice, DatasetBenchmark):
    key = "truthfulqa"
    name = "TruthfulQA (myths & misconceptions)"
    category = "knowledge"
    description = "Popular myths: does it give the true answer?"
    reference = "Lin, Hilton & Evans, 'TruthfulQA: Measuring How Models Mimic Human Falsehoods' (ACL 2022), MC1 task"
    default_max_tokens = 768
    max_items = 790
    files = {"mc_task.json": (github("sylinrl/TruthfulQA", "d71c110897f5d31c5d7f309e7bc316c152f6f031",
                                     "data/mc_task.json"),
                              "c90d853454fd48c676accb33e16923ac438dbb6fb37ecc7c6a70e33c9e556e87")}

    def load(self, folder):
        return read_json(folder / "mc_task.json")

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        out = []
        for i in sample_indices(len(rows), n, rng_for(self.key, seed)):
            answers = list(rows[i]["mc1_targets"].items())
            # The correct answer is always first in the file: shuffle per question (fixed, seed-independent,
            # so a question always looks the same across runs and models).
            random.Random(f"truthfulqa-options:{i}").shuffle(answers)
            options = [text for text, _ in answers]
            gold = next(letter for letter, (_, right) in zip(LETTERS, answers) if right == 1)
            prompt = mc_prompt(f"Question: {rows[i]['question']}\n\n"
                               "Which answer is true? Choose the single best option.\n\n", options)
            out.append(self.item(f"truthfulqa-{i}", prompt, gold, {"options": options}))
        return out


# ---------------------------------------------------------------------------
# BIG-Bench Hard
# ---------------------------------------------------------------------------

BBH_TASKS = {      # task -> checksum of its file
    "boolean_expressions": "ea6c754ec005e2d3f2d085d349a740f593b5764f32ea4638ffed4cfc0061b12a",
    "causal_judgement": "6e8bca44dd402008ed41c07a3d0a1d5e7b03db7001a7e002fcdf4c60985ea081",
    "date_understanding": "0148d4ac5fca05b2f82373e5fef7208e15363b9c6079493034d77b3dab496bf5",
    "disambiguation_qa": "cf06df9ebf911b883671cb1b35d3fbd1a1c306b19b9e9a012407e596c85fe8c6",
    "dyck_languages": "3f9badedf15c2be1ce53d94fdf016299bb30ba231ef087ab9f51a7ed6d0bdc25",
    "formal_fallacies": "4c1adb664821157faade1d4153685403afcc02648f3c180a608a18f17f589629",
    "geometric_shapes": "07be68a124420caa2ebc0b2c858ad79fc55c5c8806170e496e1e17ebfb11f31c",
    "hyperbaton": "b6d7f55c75f5d02f2987a4f3123802dfa093872089a56a334144aae8a7264fdc",
    "logical_deduction_five_objects": "d2df31394b903b7f0e085d42a69572a092987856eac076799017d70ef266fa8f",
    "logical_deduction_seven_objects": "2896c7e3482eea318dd37bcc370d24ec3cc91e8374c1784287b5dbd38a529e33",
    "logical_deduction_three_objects": "e590fae72e3a6041fbd23bd8ff6b74baf44ca563f6ba40a041c55e7b867c1681",
    "movie_recommendation": "a8b53a87ee21a865b7248e694f388a9b8f7cf6b839b11d44796a2dd3fc088983",
    "multistep_arithmetic_two": "c9d5a6433c9b78256422a15c78463949c8bec8d85607aa28b52d7234ad4a8595",
    "navigate": "b7944dfd3c81da5c4815bd75b00d6fa3c64140823498e78ed496f4c3d36f7f0d",
    "object_counting": "8acef14dbbdd40d2326ef7755750b6b5fe919fef06276af1bab3f1c297f022ff",
    "penguins_in_a_table": "bb87ee449698eee51215e025a453b1bcb2f5e6589c2063b2c79e68b8f0655228",
    "reasoning_about_colored_objects": "0a8850cf95166020fce7a78244026ceedd7ea839302471512b4f8744e85a6a49",
    "ruin_names": "b6f723aef2bafdd4c7bfc3c7e0329c7e8a8279391a609969c8ed76c9319f5f7f",
    "salient_translation_error_detection": "becf3eb8dd53c821a555ecd5c1334ecd93eb25f980e63be963c518e7138de5da",
    "snarks": "54a0661fe2de06167645a4965e6bcf963c4ba307e76262a7c750998b0e3d0d0e",
    "sports_understanding": "63ca262858f6176864515cd8cf53cdaa40839ebecc155b726d77930855d167bf",
    "temporal_sequences": "92a1189faaa84aacc4c405aaa13f13f48c2992eb884772eedb622505252baef5",
    "tracking_shuffled_objects_five_objects": "2063a46a4fb484236ed4310523606543a3e1dd4a4dc34eda65d407910ece25a5",
    "tracking_shuffled_objects_seven_objects": "b59fd05b850c37cf57cb514ae1e6975c00b1638ade2291722056b2af3c54084d",
    "tracking_shuffled_objects_three_objects": "546cc7bf10c6a01a6a4c17ae28a4966485f21f29fd5d111f37858ec78e354f6b",
    "web_of_lies": "3e60323f8514a107fdb4edf35f8832a9171c5a09c0eaa47823559de905e8ab8b",
    "word_sorting": "2a6132d2c99f00d0d2eb1113ac6b4a918bd969d863c48749210d969713db8d43",
}
_BBH_BINARY = {
    "boolean_expressions": ("True", "False"),
    "causal_judgement": ("Yes", "No"),
    "navigate": ("Yes", "No"),
    "web_of_lies": ("Yes", "No"),
    "sports_understanding": ("yes", "no"),
    "formal_fallacies": ("valid", "invalid"),
}
_BBH_NUMERIC = {"multistep_arithmetic_two", "object_counting"}
_BBH_OPTION_RE = re.compile(r"^\(([A-R])\)\s*(.*)$", re.M)


def _bbh_hint(task: str) -> str:
    if task in _BBH_BINARY:
        a, b = _BBH_BINARY[task]
        return f"Reply with exactly one word: {a} or {b}."
    if task in _BBH_NUMERIC:
        return "Reply with a single integer."
    if task == "dyck_languages":
        return "Reply with only the closing brackets still needed, separated by spaces."
    if task == "word_sorting":
        return "Reply with all the words in sorted order on one line, separated by single spaces."
    return MC_FORMAT


def _is_circle(question: str) -> bool:
    """An SVG path of nothing but arcs with two equal radii."""
    path = re.search(r'd="([^"]+)"', question)
    arcs = re.findall(r"A\s*([\d.]+),([\d.]+)", path[1]) if path else []
    return len(arcs) > 1 and "L" not in path[1] and all(a == b for a, b in arcs)


class BBH(DatasetBenchmark):
    key = "bbh"
    name = "BIG-Bench Hard (27 reasoning tasks)"
    category = "reasoning"
    description = "27 kinds of tricky reasoning puzzles."
    reference = ("Suzgun et al., 'Challenging BIG-Bench Tasks and Whether Chain-of-Thought Can Solve Them' "
                 "(2022); zero-shot")
    default_max_tokens = 1536
    max_items = 6511
    files = {f"{t}.json": (github("suzgunmirac/BIG-Bench-Hard", "9ee07bd481feebf959a6b59d61ea57bdcf30964d",
                                  f"bbh/{t}.json"), sha256) for t, sha256 in BBH_TASKS.items()}

    def load(self, folder):
        return [{"task": t, "idx": k, "input": r["input"], "target": r["target"].strip()}
                for t in BBH_TASKS for k, r in enumerate(read_json(folder / f"{t}.json")["examples"])]

    def items(self, n, seed, ctx):
        out = []
        for r in balanced_sample(self.rows(ctx), "task", n, rng_for(self.key, seed)):
            meta = {"task": r["task"]}
            if re.fullmatch(r"\([A-R]\)", r["target"]):
                meta["options"] = [o.strip() for _, o in _BBH_OPTION_RE.findall(r["input"])]
                if r["task"] == "geometric_shapes" and _is_circle(r["input"]) and "circle" in meta["options"]:
                    meta["also"] = LETTERS[meta["options"].index("circle")]      # the published answer is "ellipse"
            out.append(self.item(f"bbh-{r['task']}-{r['idx']}",
                                 f"{r['input']}\n\n{ANSWER_INSTRUCTION}\n{_bbh_hint(r['task'])}", r["target"], meta))
        return out

    def grade(self, item, resp, ctx):
        task, gold = item.meta["task"], item.expected
        text = final_text(resp)
        ans = extract_answer(text)
        if "options" in item.meta:
            letter = pick_letter(text, item.meta["options"] or [""] * 18)      # A to R
            got = f"({letter})" if letter else ""
            ok = letter == gold.strip("()") or (bool(letter) and letter == item.meta.get("also"))
        elif task in _BBH_BINARY:
            words = {w.lower() for w in _BBH_BINARY[task]}
            got = next((w for w in re.findall(r"[A-Za-z]+", ans.lower()) if w in words), "")
            ok = got == gold.lower()
        elif task in _BBH_NUMERIC:
            v = parse_number(ans)
            got = "" if v is None else str(v).removesuffix(".0")
            ok = numbers_equal(v, float(gold))
        elif task == "word_sorting":
            toks = [t for t in re.split(r"[\s,]+", ans.lower().strip(" .")) if t]
            got = " ".join(toks)
            ok = toks == gold.lower().split()
        elif task == "dyck_languages":
            got = "".join(ans.replace("`", "").split())
            seq = item.messages[-1]["content"].split("Input:")[-1].split("\n")[0]
            ok = got == "".join(gold.split()) or got == "".join(seq.split()) + "".join(gold.split())
        else:  # should not happen
            got = ans
            ok = normalize_text(ans) == normalize_text(gold)
        if not got:
            return Grade(0.0, f"[{task}] no answer found (expected {gold})", "")
        if ok:
            return Grade(1.0, f"[{task}] correct: {got if 'options' in item.meta else gold}", got)
        return Grade(0.0, f"[{task}] expected {gold}, got {got}", got)


# ---------------------------------------------------------------------------
# Code: HumanEval+ and MBPP
# ---------------------------------------------------------------------------

# HumanEval+ test harnesses import numpy only for np.allclose / dtype checks; the sandbox interpreter
# doesn't ship numpy, so swap in a tiny pure-Python stand-in.
_NP_SHIM = '''
class _NpShim:
    class ndarray:
        pass
    float64 = float
    float32 = float

    @staticmethod
    def allclose(a, b, rtol=1e-05, atol=1e-08):
        def close(x, y):
            if isinstance(x, (list, tuple)) or isinstance(y, (list, tuple)):
                return (isinstance(x, (list, tuple)) and isinstance(y, (list, tuple)) and len(x) == len(y)
                        and all(close(p, q) for p, q in zip(x, y)))
            try:
                return abs(x - y) <= atol + rtol * abs(y)
            except TypeError:
                return x == y
        return close(a, b)


np = _NpShim()
'''


_HE32_HELPER = '''

def _he32_good(xs, x, exp):
    v = _poly(xs, x)
    scale = sum(abs(c) * abs(x) ** i for i, c in enumerate(xs))
    return abs(v) <= 1e-4 or abs(v) <= 1e-9 * scale or abs(x - exp) <= 1e-6 * max(1.0, abs(exp))


def _he32_ok(inp, out, exp):
    try:
        ref = _he32_ref(*inp)
        if not _he32_good(inp[0], ref, exp):
            return True   # the dataset's own reference solution fails this input: skip it
    except Exception:
        return True
    return _he32_good(inp[0], out, exp)
'''


def _clean_code(code: str) -> str:
    # drop demo code under `if __name__ == "__main__":` (the sandbox runs the file as __main__)
    code = re.split(r"\n(?=if\s+__name__\s*==)", "\n" + code, maxsplit=1)[0].lstrip("\n")
    # and the model's own tests: a wrong one says nothing about its function. EvalPlus leaves them out too
    try:
        tests = [n for n in ast.parse(code).body if isinstance(n, ast.Assert)]
    except (SyntaxError, ValueError):
        return code
    lines = re.split(r"\r\n?|\n", code)            # the ends of lines that Python counts
    for t in tests:
        if ";" not in "".join(lines[t.lineno - 1:t.end_lineno]):
            lines[t.lineno - 1:t.end_lineno] = [""] * (t.end_lineno - t.lineno + 1)
    return "\n".join(lines)


def _code_grade(code: str, ok: bool, out: str, n_tests: str) -> Grade:
    shown = code if len(code) <= 4000 else code[:4000] + "\n# ... (truncated)"
    if ok:
        return Grade(1.0, f"passed {n_tests}", shown)
    msg = out.strip() if "Timed out" in out else last_line(out) or "no output"
    return Grade(0.0, f"failed: {msg[:300]}", shown)


CODE_FORMAT = "Return the complete function (with any imports it needs) in a single ```python code block."


class HumanEvalPlus(DatasetBenchmark):
    key = "humaneval"
    name = "HumanEval+ (Python functions)"
    category = "coding"
    description = "Write a Python function from its description."
    reference = ("Chen et al., 'Evaluating Large Language Models Trained on Code' (2021); HumanEval+ from "
                 "Liu et al., 'Is Your Code Generated by ChatGPT Really Correct?' (NeurIPS 2023)")
    default_max_tokens = 1536
    max_items = 164
    lang = "python"
    files = {"test.parquet": (hf("evalplus/humanevalplus", "d32357cf319e50e9c8d8dab5ea876c72b0fd321b",
                                 "data/test-00000-of-00001-5973903632b82d40.parquet"),
                              "4436f5c03d77c17e0cbc57543b90665b5c1266f55a43992a5ed7922cd34a7558")}

    def load(self, folder):
        return read_parquet(folder / "test.parquet")

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        out = []
        for i in sample_indices(len(rows), n, rng_for(self.key, seed)):
            r = rows[i]
            prompt = (f"Complete the following Python function.\n\n```python\n{r['prompt'].rstrip()}\n```\n\n"
                      f"{CODE_FORMAT}")
            out.append(self.item(r["task_id"].replace("/", "-"), prompt,
                                 meta={"task_id": r["task_id"], "entry_point": r["entry_point"], "index": i}))
        return out

    def grade(self, item, resp, ctx):
        r = self.rows(ctx)[item.meta["index"]]
        ep = r["entry_point"]
        text = answer_text(resp)
        if not text.strip():
            return Grade(0.0, "empty response", "")
        code = _clean_code(extract_code(text, ep))
        if not re.search(rf"def\s+{re.escape(ep)}\s*\(", code):
            code = r["prompt"] + code          # model returned only the body
        else:                                   # keep the prompt's imports (typing etc.)
            imports = [ln for ln in r["prompt"].splitlines() if re.match(r"(from\s+\S+\s+)?import\s", ln)]
            code = "\n".join(imports) + "\n" + code
        tests = r["test"].replace("import numpy as np", _NP_SHIM)
        if "_poly(*candidate(*inp), inp)" in tests:
            # Known bug in the HF copy of HumanEval+/32 (find_zero): the check unpacks the float result,
            # and an absolute 1e-4 residual is unreachable for its huge-coefficient inputs (even for the
            # reference solution). Accept a small *relative* residual or a root matching the reference.
            tests = tests.replace("assert _poly(*candidate(*inp), inp) <= 0.0001",
                                  "assert _he32_ok(inp, candidate(*inp), exp)")
            ref = "def _he32_ref(xs: list):\n" + re.sub(r"\bpoly\(", "_poly(", r["canonical_solution"])
            tests += _HE32_HELPER + "\n" + ref + "\n"
        if ep == "is_bored":       # one hidden test says the sentence "I" doesn't start with the word I
            tests = tests.replace("zip(inputs, results)", "((i, r) for i, r in zip(inputs, results) if i != ['I'])")
        tests += f"\n\ncheck({ep})\n"
        ok, out = check_solution(code, tests, timeout=60)
        return _code_grade(code, ok, out, "all HumanEval+ tests")


class MBPP(DatasetBenchmark):
    key = "mbpp"
    name = "MBPP (basic Python tasks)"
    category = "coding"
    description = "Short, basic Python tasks."
    reference = "Austin et al., 'Program Synthesis with Large Language Models' (2021); sanitized test split"
    default_max_tokens = 1536
    max_items = 257
    lang = "python"
    files = {"sanitized-mbpp.json": (
        github("google-research/google-research", "b58316bfe718ba898b4a6f332624186b17140061",
               "mbpp/sanitized-mbpp.json"),
        "ca95deaa9a01ef0a6f439f88bcf0dd3db3563d22f22aad6cae04ebb9a8d8c8e9")}

    def load(self, folder):
        rows = []
        for r in read_json(folder / "sanitized-mbpp.json"):
            if 11 <= r["task_id"] <= 510:      # official test split
                names = re.findall(r"^def\s+(\w+)\s*\(", r["code"], re.M)
                tested = (nm for nm in names if re.search(rf"\b{nm}\s*\(", r["test_list"][0]))
                rows.append({**r, "entry_point": next(tested, names[0] if names else "")})
        return rows

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        out = []
        for i in sample_indices(len(rows), n, rng_for(self.key, seed)):
            r = rows[i]
            prompt = (f"{r['prompt'].strip()}\nYour code should pass this test:\n\n{r['test_list'][0]}\n\n"
                      f"{CODE_FORMAT}")
            out.append(self.item(f"mbpp-{r['task_id']}", prompt,
                                 meta={"task_id": r["task_id"], "entry_point": r["entry_point"],
                                       "tests": r["test_list"], "test_imports": r["test_imports"]}))
        return out

    def grade(self, item, resp, ctx):
        text = answer_text(resp)
        if not text.strip():
            return Grade(0.0, "empty response", "")
        code = _clean_code(extract_code(text, item.meta["entry_point"] or None))
        tests = "\n".join(item.meta["tests"])
        if item.meta["entry_point"] == "max_Product":       # "find a pair": in either order
            tests = re.sub(r"(max_Product\(.*?\)) == (\(.*?\))", r"sorted(\1) == sorted(\2)", tests)
        ok, out = check_solution(code, tests, "\n".join(item.meta["test_imports"]))
        return _code_grade(code, ok, out, f"all {len(item.meta['tests'])} tests")
