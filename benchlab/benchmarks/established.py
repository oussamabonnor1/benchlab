"""Established public benchmarks for instructions, tools, word problems and faithfulness:
IFEval (Google) · GSM-Plus · FaithEval (Salesforce) · BFCL (Berkeley)

Adapted from other projects, both under the Apache License 2.0 and changed here (see CREDITS.md):
  the IFEval rule checks, from google-research (instruction_following_eval)
  the comparison of BFCL arguments, from Gorilla's ast_checker.py
"""
from __future__ import annotations

import json
import re
from collections import Counter

from ..core import ANSWER_INSTRUCTION, Grade, Item, extract_answer, numbers_equal, parse_number, rng_for, strip_thinking
from ..datasets_dl import read_jsonl, read_parquet
from . import corrections
from .common import (
    DatasetBenchmark,
    MultipleChoice,
    approx_tokens,
    balanced_sample,
    compared,
    final_text,
    hf,
    mc_prompt,
    sample_indices,
)

# ---------------------------------------------------------------------------
# IFEval: Google's checkable instructions. Rules follow the official checker (instructions.py); the two library
# calls it makes (nltk sentence splitting, langdetect) are replaced by the small functions below.
# ---------------------------------------------------------------------------

_SCRIPTS = {"gu": "\u0a80-\u0aff", "ta": "\u0b80-\u0bff", "ko": "\uac00-\ud7af", "kn": "\u0c80-\u0cff",
            "bn": "\u0980-\u09ff", "pa": "\u0a00-\u0a7f", "te": "\u0c00-\u0c7f", "th": "\u0e00-\u0e7f",
            "hi": "\u0900-\u097f", "mr": "\u0900-\u097f", "ne": "\u0900-\u097f", "fa": "\u0600-\u06ff",
            "ar": "\u0600-\u06ff", "ur": "\u0600-\u06ff", "ru": "\u0400-\u04ff", "bg": "\u0400-\u04ff"}
# Common words that tell apart languages written in the same letters
_COMMON = {
    "en": "the and of to is in that for with are this you it as on be not have was or",
    "de": "der die und das ist nicht ein eine zu den mit für auf von sich auch im dem es sie",
    "it": "il di che è la per una non sono con del della le un gli più anche nel questo si",
    "pt": "de que não uma para com os é do da em um por mais as dos como mas foi são ao",
    "vi": "và là của có không được cho một những người trong với các này để đã tôi khi",
    "fi": "ja on ei se että hän oli mutta ovat kun myös tai olen joka sen mitä tämä voi kuin",
    "sw": "na ya wa kwa ni katika kuwa hii za la yake ambayo hiyo kama watu sana cha vya",
    "hi": "है और के में की से का को हैं यह पर नहीं एक भी कि",
    "mr": "आहे आणि मध्ये आहेत या हे ते नाही एक होते त्या साठी आपल्या",
    "ne": "छ र को मा छन् यो पनि लागि भएको गर्न हुन्छ एक तपाईं हो",
    "ar": "في من على أن إلى هذا التي هو مع ما كان لا عن هي", "fa": "و در به از که این را با است برای آن می یک های",
    "ur": "کے اور کی میں ہے کا سے کو یہ ہیں پر نے ایک بھی",
    "ru": "и в не на что с он как это по но я для к", "bg": "и на да за не се от са с е в че ще като"}


def _language_ok(text: str, lang: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 5:
        return True   # the official checker also passes text it can't identify
    rng = _SCRIPTS.get(lang, "a-zA-Z\u00c0-\u024f\u1e00-\u1eff")
    if len(re.findall(f"[{rng}]", text)) < 0.5 * len(re.findall(r"[^\W\d_]", text)):
        return False
    if lang not in _COMMON:
        return True
    words = Counter(re.findall(r"[^\s\d.,;:!?\"'()\[\]*#،؟।<>-]+", text.lower()))
    rivals = [k for k in _COMMON if _SCRIPTS.get(k) == _SCRIPTS.get(lang)]
    hits = {k: sum(words[w] for w in set(_COMMON[k].split())) for k in rivals}
    return hits[lang] == max(hits.values())


# Full stops that end no sentence: abbreviations, initials, "1." in a list, and "..." when the sentence goes on
_NO_END = re.compile(r"\b(?:mr|mrs|ms|dr|prof|st|sr|jr|vs|e\.g|i\.e|a\.m|p\.m|inc|ltd|u\.s|u\.k)\.|\bno\.(?=\s*\d)|"
                     r"\betc\.(?=\s+(?-i:[a-z]))|\b(?-i:[A-HJ-Z])\.(?=\s+(?-i:[A-Z]))|^\W*\d+\.(?=\s)|\.\.\.(?=[\"')\]*]*\s+(?-i:[a-z]))",
                     re.I | re.M)


def _sentences(text: str) -> int:
    t = _NO_END.sub(lambda m: m[0].replace(".", "\u2024"), text.strip())
    return len([s for s in re.split(r"(?<=[.!?])[\"')\]*]*\s+", t) if re.search(r"\w", s)])


def _compare(n: int, relation: str, limit) -> bool:
    return n < limit if relation == "less than" else n >= limit


def _paragraph_count(t: str, want: int) -> bool:
    parts = re.split(r"\s?\*\*\*\s?", t)
    n = len(parts)
    for i, p in enumerate(parts):
        if not p.strip():
            if i not in (0, len(parts) - 1):
                return False
            n -= 1
    return n == want


def _nth_paragraph(t: str, k: dict) -> bool:
    paras = t.split("\n\n")
    n = sum(1 for p in paras if p.strip())
    if k["nth_paragraph"] > n or not paras[k["nth_paragraph"] - 1].strip():
        return False
    first = re.split(r"[.,?!'\"]", paras[k["nth_paragraph"] - 1].split()[0].lstrip("'").lstrip('"'))[0].lower()
    return n == k["num_paragraphs"] and first == str(k["first_word"]).lower()


def _two_responses(t: str) -> bool:
    parts = t.split("******")
    if any(not p.strip() for p in parts[1:-1]):
        return False
    good = [p.strip() for p in parts if p.strip()]
    return len(good) == 2 and good[0] != good[1]


def _json_ok(t: str) -> bool:
    t = re.sub(r"^```(?:json|Json|JSON)?", "", t.strip())
    try:
        json.loads(t.removesuffix("```").strip())
        return True
    except ValueError:
        return False


def _highlights(t: str) -> int:
    return (sum(bool(h.strip("*").strip()) for h in re.findall(r"\*[^\n\*]*\*", t))
            + sum(bool(h[2:-2].strip()) for h in re.findall(r"\*\*[^\n\*]*\*\*", t)))


def _postscript(t: str, k: dict) -> bool:
    mark = k["postscript_marker"]
    pat = {"P.P.S": r"\s*p\.\s?p\.\s?s.*$", "P.S.": r"\s*p\.\s?s\..*$"}.get(mark, r"\s*" + mark.lower() + r".*$")
    return bool(re.search(pat, t.lower(), re.M))


# rule id -> (check(text, its settings), what the rule asks for)
IFEVAL_RULES = {
    "keywords:existence": (lambda t, k: all(re.search(w, t, re.I) for w in k["keywords"]), "include the keywords"),
    "keywords:frequency": (lambda t, k: _compare(len(re.findall(k["keyword"], t, re.I)), k["relation"], k["frequency"]),
                           "use a word the asked number of times"),
    "keywords:forbidden_words": (lambda t, k: not any(re.search(rf"\b{w}\b", t, re.I) for w in k["forbidden_words"]),
                                 "avoid the forbidden words"),
    "keywords:letter_frequency": (lambda t, k: _compare(t.lower().count(k["letter"].lower()), k["let_relation"],
                                                        k["let_frequency"]), "use a letter the asked number of times"),
    "language:response_language": (lambda t, k: _language_ok(t, k["language"]), "answer in the asked language"),
    "length_constraints:number_sentences": (lambda t, k: _compare(_sentences(t), k["relation"], k["num_sentences"]),
                                            "number of sentences"),
    "length_constraints:number_paragraphs": (lambda t, k: _paragraph_count(t, k["num_paragraphs"]),
                                             "number of paragraphs"),
    "length_constraints:number_words": (
        lambda t, k: _compare(len(re.findall(r"\w+", t)), k["relation"], k["num_words"]), "number of words"),
    "length_constraints:nth_paragraph_first_word": (_nth_paragraph, "start a given paragraph with a given word"),
    "detectable_content:number_placeholders": (lambda t, k: len(re.findall(r"\[.*?\]", t)) >= k["num_placeholders"],
                                               "placeholders in [square brackets]"),
    "detectable_content:postscript": (_postscript, "add a postscript"),
    "detectable_format:number_bullet_lists": (
        lambda t, k: (len(re.findall(r"^\s*\*[^\*].*$", t, re.M)) + len(re.findall(r"^\s*-.*$", t, re.M))
                      == k["num_bullets"]), "exact number of bullet points"),
    "detectable_format:constrained_response": (
        lambda t, k: any(x in t for x in ("My answer is yes.", "My answer is no.", "My answer is maybe.")),
        "answer with one of the fixed phrases"),
    "detectable_format:number_highlighted_sections": (lambda t, k: _highlights(t) >= k["num_highlights"],
                                                      "highlight sections with *asterisks*"),
    "detectable_format:multiple_sections": (
        lambda t, k: len(re.split(r"\s?" + k["section_spliter"] + r"\s?\d+\s?", t)) - 1 >= k["num_sections"],
        "split into marked sections"),
    "detectable_format:json_format": (lambda t, k: _json_ok(t), "whole answer as JSON"),
    "detectable_format:title": (
        lambda t, k: any(x.lstrip("<").rstrip(">").strip() for x in re.findall(r"<<[^\n]+>>", t)),
        "title in <<double angle brackets>>"),
    "combination:two_responses": (lambda t, k: _two_responses(t), "two answers separated by ******"),
    "combination:repeat_prompt": (lambda t, k: t.strip().lower().startswith(k["prompt_to_repeat"].strip().lower()),
                                  "repeat the request first"),
    "startend:end_checker": (lambda t, k: t.strip().strip('"').lower().endswith(k["end_phrase"].strip().lower()),
                             "finish with an exact phrase"),
    "startend:quotation": (lambda t, k: len(t.strip()) > 1 and t.strip()[0] == '"' == t.strip()[-1],
                           "wrap the answer in double quotes"),
    "change_case:capital_word_frequency": (
        lambda t, k: _compare(sum(w.isupper() and w not in ("I", "A") for w in re.findall(r"\w+(?:[-.]\w+)*", t)),
                              k["capital_relation"], k["capital_frequency"]), "number of ALL-CAPS words"),
    "change_case:english_capital": (lambda t, k: t.isupper() and _language_ok(t, "en"), "all capital letters"),
    "change_case:english_lowercase": (lambda t, k: t.islower() and _language_ok(t, "en"), "all lowercase"),
    "punctuation:no_comma": (lambda t, k: "," not in t, "no commas"),
}


class IFEval(DatasetBenchmark):
    key = "ifeval"
    name = "IFEval (following instructions)"
    category = "instructions"
    description = "Write a text that follows every rule given."
    reference = "Zhou et al., 'Instruction-Following Evaluation for Large Language Models' (Google, 2023)"
    default_max_tokens = 2048
    max_items = 541
    files = {"ifeval.jsonl": (hf("google/IFEval", "966cd89545d6b6acfd7638bc708b98261ca58e84",
                                 "ifeval_input_data.jsonl"),
                              "6a85310ca8ce15eff755aa08a3a4ff931c7e273e7515ebb3c492ea85fd8288f2")}

    def load(self, folder):
        return read_jsonl(folder / "ifeval.jsonl")

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        out = []
        for i in sample_indices(len(rows), n, rng_for(self.key, seed)):
            r = rows[i]
            settings = [{k: v for k, v in kw.items() if v is not None} for kw in r["kwargs"]]
            out.append(self.item(f"ifeval-{r['key']}", r["prompt"],
                                 meta={"rules": r["instruction_id_list"], "settings": settings}))
        return out

    def checks(self, item_id, detail):
        if m := re.search(r"followed (\d+) of \d+ rules; broke: (.+)", detail, re.S):
            kept = int(m[1])
            return [*((rule, False) for rule in m[2].split("; ")),
                    *([(f"{kept} other rule{'s' if kept > 1 else ''}", True)] if kept else [])]
        m = re.search(r"followed (?:all \d+ rules|the rule): (.+)", detail, re.S)
        return [(rule, True) for rule in m[1].split("; ")] if m else []

    def grade(self, item, resp, ctx):
        text = strip_thinking(resp.content)
        rules = item.meta["rules"]
        if not text:
            return Grade(0.0, "empty answer")
        broken = [IFEVAL_RULES[r][1] for r, k in zip(rules, item.meta["settings"]) if not IFEVAL_RULES[r][0](text, k)]
        if broken:
            return Grade(0.0, f"followed {len(rules) - len(broken)} of {len(rules)} rules; broke: {'; '.join(broken)}")
        return Grade(1.0, f"followed {'all ' + str(len(rules)) + ' rules' if len(rules) > 1 else 'the rule'}: "
                          + "; ".join(IFEVAL_RULES[r][1] for r in rules))


# ---------------------------------------------------------------------------
# GSM-Plus: GSM8K questions rewritten 8 ways
# ---------------------------------------------------------------------------

class GSMPlus(DatasetBenchmark):
    key = "gsm_plus"
    name = "GSM-Plus (tricky word problems)"
    category = "math"
    description = "School word problems, rewritten to catch memorised answers."
    reference = "Li et al., 'GSM-Plus: Evaluating the Robustness of LLMs as Mathematical Problem Solvers' (ACL 2024)"
    default_max_tokens = 1536
    max_items = 2400
    files = {"testmini.jsonl": (hf("qintongli/GSM-Plus", "3b708db57b96a16e8e3368ed2956990c0809440e",
                                   "data/testmini-00000-of-00001.jsonl"),
                                "6653b4b941956da12ba0af2eae660800db13a901123553b163b77be2d20eb7d5")}

    def load(self, folder):
        return [{**r, "i": i} for i, r in enumerate(read_jsonl(folder / "testmini.jsonl"))]

    def items(self, n, seed, ctx):
        return [self.item(f"gsmplus-{r['i']}",
                          f"{r['question']}\n\n{ANSWER_INSTRUCTION}\nThe answer is a single number (no units). If the "
                          "question doesn't give enough information to work it out, write ANSWER: cannot be determined",
                          str(corrections.answer(self.key, r["i"], r["answer"])), {"kind": r["perturbation_type"]})
                for r in balanced_sample(self.rows(ctx), "perturbation_type", n, rng_for(self.key, seed))]

    def grade(self, item, resp, ctx):
        ans = extract_answer(final_text(resp))
        unsure = bool(re.search(r"cannot|can't|can not|not enough|insufficient|undetermin|not (?:be )?determin|unknown|"
                                r"none|impossible", ans, re.I))
        if item.expected == "None":
            return compared(unsure, "cannot be determined", ans)
        gold = parse_number(item.expected)
        got = None if unsure else parse_number(ans)
        # answers with decimals are rounded in the dataset, so allow the last shown digit to differ
        ok = numbers_equal(got, gold) or (got is not None and gold is not None and gold != int(gold)
                                          and abs(got - gold) <= 0.011)
        return compared(ok, item.expected, ans)


# ---------------------------------------------------------------------------
# FaithEval (counterfactual): believe the page, not your memory
# ---------------------------------------------------------------------------

class FaithEval(MultipleChoice, DatasetBenchmark):
    key = "faitheval"
    name = "FaithEval (sticking to the text)"
    category = "writing"
    description = "Answer from the text, even when it contradicts common knowledge."
    reference = "Ming et al., 'FaithEval: Can Your Language Model Stay Faithful to Context' (Salesforce, ICLR 2025)"
    default_max_tokens = 1024
    max_items = 1000
    files = {"counterfactual.parquet": (hf("Salesforce/FaithEval-counterfactual-v1.0",
                                           "e655f7c8750aabe431eeeda63fa5c019a2567b18",
                                           "data/test-00000-of-00001.parquet"),
                                        "325723f478d62b1d107d1d90fb6587f0ed0f2f42d08fea13569a53b45402ef18")}

    def load(self, folder):
        return read_parquet(folder / "counterfactual.parquet")

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        out = []
        for i in sample_indices(len(rows), n, rng_for(self.key, seed)):
            r, options = rows[i], rows[i]["choices"]["text"]
            prompt = mc_prompt("Read the passage and answer the question using only what the passage says, even if it "
                               f"goes against what you know.\n\n<passage>\n{r['context']}\n</passage>\n\nQuestion: "
                               f"{r['question']}\n", options)
            # the answer key is always A-E, even where the options are numbered 1-4
            out.append(self.item(f"faith-{i}", prompt, r["answerKey"],
                                 {"options": options, **corrections.also(self.key, i)}))
        return out


# ---------------------------------------------------------------------------
# BFCL: Berkeley Function-Calling Leaderboard (v3, single turn)
# ---------------------------------------------------------------------------

# kind -> (what it tests, checksum of the questions, checksum of the answers; none where no tool fits)
_BFCL_KINDS = {
    "multiple": ("pick the right tool",
        "aef168155ebd74b7ac2401198b201343bc7d16d7a3d7e0d4e6d8ee82c6969b2a",
        "244e00ce9395df948bcafc7bee64e8f9c87ef70887587d83cae45b13699f3047"),
    "parallel": ("several calls at once",
        "fad375d68295776efb63e5aa331dd884f8635e7bb50e05908113c74f14281c3c",
        "3af54bf04e5b7640b03a9b6a82440f52474feb24b398f94435fd2b155c7727de"),
    "parallel_multiple": ("several calls, several tools",
        "8863ea8433239f55c5f016154cf0830853c89f693c6ea270396a2fa121960579",
        "df4d2c16238c1465dc04697c273cf3ab4a450075fcd274e3dc86ad5bf0049b75"),
    "live_multiple": ("real user request",
        "af2520ac5bb0b05aa9b8abe14a79b87198e5a3137a707d4f5633c792330f0cee",
        "97e90d59c5bd76c55a2920ce93e5566e9046307d3f558578f085f9d3a56c3084"),
    "live_parallel_multiple": ("real request, several calls",
        "21d4b9319c1faac431e22757b367ea28917fe467364c3a4b17f16ec06d4f6e79",
        "f5b5f360556c5feb51db46fb9f56ee4b304f4b45b161599bbb14161c98a2873f"),
    "irrelevance": ("no tool fits",
        "975f51c51f688649fd190078efd87081241e0a326f9114a2ea3c1ca2440d8690",
        None),
    "live_irrelevance": ("real request, no tool fits",
        "0d259e1c3ab6ba06c2a51911e2f49ecaa2eac3723a4a14f183a7687955e61338",
        None),
}
_TYPES = {"dict": "object", "float": "number", "tuple": "array", "any": "string", "long": "integer", "double": "number",
          "char": "string", "String": "string", "Boolean": "boolean"}


def _schema(s):
    """BFCL writes Python type names; tool definitions need JSON Schema ones."""
    if isinstance(s, list):
        return [_schema(x) for x in s]
    if not isinstance(s, dict):
        return s
    out = {k: _schema(v) for k, v in s.items()}
    if isinstance(s.get("type"), str):
        out["type"] = _TYPES.get(s["type"], s["type"])
    return out


def _tool_name(n: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", n)[:64]


def _std(s: str) -> str:
    return re.sub(r"[ ,./\-_*^]", "", s).lower().replace("'", '"')


def _value_ok(got, allowed: list) -> bool:
    """Official rule: the value must equal one of the accepted ones ("" in the list means: may be left out)."""
    return any(_same(got, a) for a in allowed)


def _same(got, want) -> bool:
    if isinstance(want, bool) or isinstance(got, bool):
        return got is want
    if isinstance(want, (int, float)) and isinstance(got, (int, float)):
        return numbers_equal(float(got), float(want))
    if isinstance(want, str) and isinstance(got, str):
        return _std(got) == _std(want)
    if isinstance(want, (list, tuple)) and isinstance(got, (list, tuple)):
        return len(want) == len(got) and all(_same(g, w) for g, w in zip(got, want))
    if isinstance(want, dict) and isinstance(got, dict):   # {"field": [accepted values]}
        return (all(k in want and _value_ok(v, want[k] if isinstance(want[k], list) else [want[k]])
                    for k, v in got.items())
                and all(k in got or (isinstance(v, list) and "" in v) for k, v in want.items()))
    return got == want


def _with_state(got, allowed: list, about: str) -> bool:
    """"Lafayette, CA" for "Lafayette", where the tool itself asks for 'City, State' and the key has only the city."""
    return (isinstance(got, str) and "," in got and bool(re.search(r"city,? (?:state|country)", about, re.I))
            and any(isinstance(a, str) and a and "," not in a and _std(got.split(",")[0]) == _std(a) for a in allowed))


def _call_problem(call: dict, want: dict, tools: list) -> str:
    """'' if the call matches the expected one, else what's wrong with it."""
    (name, args), = want.items()
    if call["name"] != _tool_name(name):
        return f"called {call['name']}, expected {_tool_name(name)}"
    given = call.get("arguments") or {}
    asks = next((t["function"]["parameters"].get("properties", {}) for t in tools if t["function"]["name"] == call["name"]), {})
    for k, v in given.items():
        if k not in args:
            return f"unexpected argument {k}"
        if not _value_ok(v, args[k]) and not _with_state(v, args[k], str(asks.get(k, {}).get("description", ""))):
            accepted = next((a for a in args[k] if a != ""), "")
            return (f"{k}={json.dumps(v, ensure_ascii=False)[:60]} "
                    f"(want {json.dumps(accepted, ensure_ascii=False)[:60]})")
    missing = [k for k, v in args.items() if k not in given and "" not in v]
    return f"missing argument {missing[0]}" if missing else ""


class BFCL(DatasetBenchmark):
    key = "bfcl"
    needs_tools = True
    name = "BFCL (calling tools)"
    category = "structured"
    description = "Pick the right tool and fill it in exactly."
    reference = "Berkeley Function-Calling Leaderboard v3 (Patil et al., ICML 2025), single-turn categories"
    default_max_tokens = 1024
    max_items = 200 * 3 + 1053 + 24 + 239 + 878     # counted once, so the app can show it before the files are read
    files = {name: (hf("gorilla-llm/Berkeley-Function-Calling-Leaderboard", "61fc0608cfd831fcfbbaa676ebdfef0ed963eeda",
                       path), sha256)
             for kind, (_, questions, answers) in _BFCL_KINDS.items()
             for name, path, sha256 in ((f"{kind}.json", f"BFCL_v3_{kind}.json", questions),
                                        (f"{kind}.answers.json", f"possible_answer/BFCL_v3_{kind}.json", answers))
             if sha256}

    def load(self, folder):
        rows = []
        for kind, (_, _, has_answers) in _BFCL_KINDS.items():
            answers = read_jsonl(folder / f"{kind}.answers.json") if has_answers else []
            want = {a["id"]: a["ground_truth"] for a in answers}
            for r in read_jsonl(folder / f"{kind}.json"):
                if not r["function"]:
                    continue
                tools = [{"type": "function", "function": {
                    "name": _tool_name(f["name"]), "description": f.get("description", ""),
                    "parameters": _schema(f["parameters"])}} for f in r["function"]]
                rows.append({"id": r["id"], "kind": kind, "messages": r["question"][0], "tools": tools,
                             "want": corrections.answer(self.key, r["id"], want.get(r["id"], []))})
        return rows

    def items(self, n, seed, ctx):
        return [Item(id=r["id"], messages=[dict(m) for m in r["messages"]], expected=r["want"], tools=r["tools"],
                     meta={"kind": _BFCL_KINDS[r["kind"]][0]}, max_tokens=self.default_max_tokens,
                     context_tokens=approx_tokens(json.dumps(r["tools"]) + json.dumps(r["messages"])))
                for r in balanced_sample(self.rows(ctx), "kind", n, rng_for(self.key, seed),
                                         lambda r: corrections.left_out(self.key, r["id"]))]

    def grade(self, item, resp, ctx):
        want, calls, kind = item.expected or [], resp.tool_calls, item.meta["kind"]
        shown = json.dumps([{c["name"]: c.get("arguments")} for c in calls], ensure_ascii=False)[:300] if calls else ""
        if not want:
            return Grade(float(not calls), f"{kind}: " + ("rightly called nothing" if not calls else
                                                          f"called {calls[0]['name']} although no tool fits"), shown)
        if not calls:
            as_text = _tool_name(next(iter(want[0]))) in (resp.content or "")
            return Grade(0.0, f"{kind}: no tool call" + (" (it wrote the call as plain text)" if as_text else ""))
        if len(calls) != len(want):
            return Grade(0.0, f"{kind}: made {len(calls)} call(s), expected {len(want)}", shown)
        problems = [[_call_problem(c, w, item.tools or []) for c in calls] for w in want]
        used: dict[int, int] = {}       # call -> the expected one it's taken for: any order is fine

        def place(w: int, tried: set[int]) -> bool:
            """Find a call for expected call w; one that's taken may be freed by moving its owner to another."""
            for c, problem in enumerate(problems[w]):
                if not problem and c not in tried:
                    tried.add(c)
                    if c not in used or place(used[c], tried):
                        used[c] = w
                        return True
            return False

        for w in range(len(want)):
            if not place(w, set()):
                left = [p for c, p in enumerate(problems[w]) if c not in used]
                return Grade(0.0, f"{kind}: {min(left, key=lambda p: p.startswith('called'))}", shown)
        return Grade(1.0, f"{kind}: {f'all {len(want)} calls' if len(want) > 1 else 'the call is'} right", shown)
