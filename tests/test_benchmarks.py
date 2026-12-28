"""Every benchmark: the same seed gives the same questions, right answers get full marks and wrong ones don't."""
import datetime as dt
import json

import pytest
from conftest import needs_sandbox

from benchlab import benchmarks, sandbox, toolchains  # noqa: F401  (benchmarks: registers them)
from benchlab.benchmarks import corrections, languages
from benchlab.benchmarks.common import check_solution
from benchlab.benchmarks.ruler import _est
from benchlab.core import CATEGORIES, REGISTRY, RETIRED, Item, ModelResponse, RunContext
from benchlab.explain import HOW
from benchlab.profiles import BUILTIN

PROCEDURAL = ["calendar", "date_math", "arithmetic", "web_of_lies", "zebra", "text_ops", "json_extract", "ruler"]
BUILT_IN = [k for k, b in REGISTRY.items() if b.source != "custom"]


@pytest.fixture
def ctx(tmp_path):
    return RunContext(data_dir=tmp_path, profile=BUILTIN["medium"])


def right_answer(item) -> str:
    if isinstance(item.expected, dict):
        return json.dumps(item.expected)
    if isinstance(item.expected, list):
        return " ".join(item.expected)
    return f"I worked it out.\nANSWER: {item.expected}"


@pytest.mark.parametrize("key", [*PROCEDURAL, "trivia", "code_tasks", "threejs"])
def test_seed_decides_the_questions(key, ctx):
    bench = REGISTRY[key]
    assert bench.items(12, 7, ctx) == bench.items(12, 7, ctx)
    assert bench.items(12, 7, ctx) != bench.items(12, 8, ctx)
    assert len({it.id for it in bench.items(12, 7, ctx)}) == 12


@pytest.mark.parametrize("key", [*PROCEDURAL, "trivia"])
def test_grading(key, ctx):
    bench = REGISTRY[key]
    items = bench.items(30, 7, ctx)
    for item in items:
        g = bench.grade(item, ModelResponse(content=right_answer(item)), ctx)
        assert g.score == 1, (item.messages, g.detail)
        for wrong in ("", "ANSWER: I don't know", "{}"):
            assert bench.grade(item, ModelResponse(content=wrong), ctx).score < 0.5, (item.messages, wrong)


@pytest.mark.parametrize("key", ["date_math", "web_of_lies"])
def test_not_knowing_is_not_no(key, ctx):
    bench = REGISTRY[key]
    item = next(it for it in bench.items(30, 7, ctx) if it.expected == "No")
    for reply, score in (("No.", 1), ("no, it isn't", 1), ("Not enough information", 0), ("None", 0), ("Nothing", 0)):
        assert bench.grade(item, ModelResponse(content=f"ANSWER: {reply}"), ctx).score == score, reply


def test_expected_numbers_are_shown_in_full(ctx):
    bench = REGISTRY["arithmetic"]
    item = Item("x", [], expected="49033600.0")
    assert bench.grade(item, ModelResponse(content="ANSWER: 1"), ctx).detail == "expected 49033600, got 1"


@pytest.mark.parametrize("cities, score", [
    (["Paris", "Rome"], 1), (["Rome", "Paris"], 1),         # Rome fits both, so Paris has to take the first
    (["Rome", "Rome"], 1), (["Paris", "Paris"], 0), (["Rome", "Oslo"], 0), (["Rome"], 0),
])
def test_parallel_calls_in_any_order(cities, score, ctx):
    item = Item("x", [], expected=[{"weather": {"city": ["Paris", "Rome"]}}, {"weather": {"city": ["Rome"]}}],
                meta={"kind": "several calls"})
    calls = [{"name": "weather", "arguments": {"city": c}} for c in cities]
    assert REGISTRY["bfcl"].grade(item, ModelResponse(tool_calls=calls), ctx).score == score


@pytest.mark.parametrize("city, asks, score", [
    ("Lafayette, CA", "in the format 'City, State'", 1), ("Lafayette, CA", "The name of the city", 0),
    ("Boston, MA", "in the format 'City, State'", 0), ("Lafayette", "in the format 'City, State'", 1),
])
def test_a_city_written_the_way_the_tool_asks(city, asks, score, ctx):
    tool = {"function": {"name": "find", "parameters": {"properties": {"city": {"description": asks}}}}}
    item = Item("x", [], expected=[{"find": {"city": ["Lafayette"]}}], tools=[tool], meta={"kind": "right tool"})
    calls = [{"name": "find", "arguments": {"city": city}}]
    assert REGISTRY["bfcl"].grade(item, ModelResponse(tool_calls=calls), ctx).score == score


def test_a_wrong_public_answer_is_corrected_and_the_other_questions_stay(ctx, monkeypatch):
    bench = REGISTRY["mmlu_pro"]
    rows = [{"question_id": i, "category": "maths", "question": "?", "options": ["x", "y", "z", "z"], "answer": "C"}
            for i in (*range(1, 9), 481, 7687, 11138)]
    monkeypatch.setattr(type(bench), "rows", lambda self, ctx: rows)
    asked = {it.id: it for it in bench.items(None, 7, ctx)}
    assert len(asked) == 10 and "mmlu_pro-481" not in asked           # it needs a table that isn't there
    score = lambda n, letter: bench.grade(asked[f"mmlu_pro-{n}"], ModelResponse(content=f"ANSWER: ({letter})"), ctx).score  # noqa: E731
    assert [score(1, x) for x in "ABCD"] == [0, 0, 1, 1]               # the right option is there twice
    assert [score(7687, x) for x in "ABCD"] == [1, 0, 0, 0]            # the published answer is wrong
    assert [score(11138, x) for x in "ABCD"] == [0, 1, 1, 1]           # a second one is just as right
    monkeypatch.setattr(corrections, "LEFT_OUT", {})
    assert [i for i in (it.id for it in bench.items(None, 7, ctx)) if i != "mmlu_pro-481"] == list(asked)


@pytest.mark.parametrize("radii, circle", [("5.00,5.00", 1), ("5.00,3.00", 0)])
def test_a_circle_is_not_only_an_ellipse(radii, circle, ctx, monkeypatch):
    bench = REGISTRY["bbh"]
    text = f'This SVG path element <path d="M 1,2 A {radii} 0.00 1,0 3,4 A {radii} 0.00 1,0 1,2"/> draws a\nOptions:\n'
    row = {"task": "geometric_shapes", "idx": 1, "input": text + "(A) circle\n(B) kite\n(C) ellipse", "target": "(C)"}
    monkeypatch.setattr(type(bench), "rows", lambda self, ctx: [row])
    item, = bench.items(None, 7, ctx)
    assert [bench.grade(item, ModelResponse(content=f"ANSWER: ({x})"), ctx).score for x in "ABC"] == [circle, 0, 1]


@needs_sandbox
@pytest.mark.parametrize("code, score", [
    ("def max_Product(a):\n    return (-6, -4)\n\nassert max_Product([1]) == 3", 1),        # only its own test is wrong
    ("def max_Product(a):\n    return (-6, 5)", 0), ("def max_product(a):\n    return (-6, -4)", 0),
])
def test_only_the_function_is_judged(code, score, ctx):
    item = Item("x", [], meta={"entry_point": "max_Product", "tests": ["assert max_Product([-4, 5, -6]) == (-4,-6)"],
                               "test_imports": []})
    assert REGISTRY["mbpp"].grade(item, ModelResponse(content=f"```python\n{code}\n```"), ctx).score == score


@pytest.mark.parametrize("key", ["calendar", "zebra"])
def test_naming_every_option_is_not_an_answer(key, ctx):
    bench = REGISTRY[key]
    items = bench.items(30, 7, ctx)
    everything = "ANSWER: " + ", ".join(sorted({it.expected for it in items}))
    assert not any(bench.grade(it, ModelResponse(content=everything), ctx).score for it in items)


def test_repeating_the_whole_document_is_not_an_answer(ctx):
    bench = REGISTRY["ruler"]
    for it in bench.items(12, 7, ctx):
        words = set(it.messages[0]["content"].partition("<")[2].split())
        assert bench.grade(it, ModelResponse(content="ANSWER: " + " ".join(sorted(words))), ctx).score < 0.6, it.meta


@pytest.mark.parametrize("size", [24_000, 32_000, 100_000])
def test_a_document_full_of_keys_is_as_long_as_it_says(size, ctx):
    ctx.profile = {"needle_sizes": [size]}
    [it] = REGISTRY["ruler"].items(1, 7, ctx)
    assert 0.8 * size < _est(it.messages[0]["content"]) < 1.2 * size


def test_calendar_answers_by_hand(ctx):
    """Zeller's congruence, so the answers aren't only checked with the library that made them."""
    for item in REGISTRY["calendar"].items(300, 7, ctx):
        date = dt.date.fromisoformat(item.meta["date"])
        assert str(date.year) in item.messages[-1]["content"]
        y, m = (date.year, date.month) if date.month > 2 else (date.year - 1, date.month + 12)
        day = (date.day + 13 * (m + 1) // 5 + y + y // 4 - y // 100 + y // 400) % 7
        assert item.expected == ["Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"][day]


def test_json_extract_gives_partial_credit(ctx):
    bench = REGISTRY["json_extract"]
    item = bench.items(1, 7, ctx)[0]
    answer = {**item.expected, "total": -1}
    assert 0.5 < bench.grade(item, ModelResponse(content=json.dumps(answer)), ctx).score < 1


def test_json_extract_shows_the_correct_value_of_a_saved_answer(ctx):
    bench = REGISTRY["json_extract"]
    for item in bench.items(12, 622567, ctx):
        prompt, right = json.dumps(item.messages), item.expected
        assert all(ok and correct == got for _, correct, got, ok in bench.fields(item.id, prompt, json.dumps(right)))
        wrong = bench.fields(item.id, prompt, json.dumps({**right, "total": 1, "items": "none", "express": None}))
        assert {name for name, *_, ok in wrong if not ok} == {"total", "items", "express"}
    saved = bench.items(3, 622567, ctx)[2]
    fields = bench.fields(saved.id, json.dumps(saved.messages), json.dumps({**saved.expected, "total": 1211.0}))
    assert [f for f in fields if not f[3]] == [("total", "1,227", "1,211", False)]
    # nothing to compare: another version's question, no JSON, a list, an id of something else
    asked = json.dumps(saved.messages)
    for item_id, prompt, answer in ((saved.id, "[]", "{}"), (saved.id, "{", "{}"), (saved.id, asked, "sorry"),
                                    (saved.id, asked, "[1]"), ("x", "[]", "{}")):
        assert bench.fields(item_id, prompt, answer) == []


@needs_sandbox
def test_code_tasks_accept_their_own_solutions(ctx):
    bench = REGISTRY["code_tasks"]
    for item in bench.items(None, 7, ctx):
        reply = f"```python\n{item.expected['reference']}\n```"
        g = bench.grade(item, ModelResponse(content=reply), ctx)
        assert g.score == 1, (item.id, g.detail)
    assert bench.grade(item, ModelResponse(content="```python\nx = 1\n```"), ctx).score == 0
    assert bench.grade(item, ModelResponse(content="I can't."), ctx).score == 0


@needs_sandbox
def test_leaving_early_is_not_passing():
    assert check_solution("def f(): return 1", "assert f() == 1")[0]
    assert not check_solution("def f(): return 1", "assert f() == 2")[0]
    assert not check_solution("import os\nos._exit(0)", "assert f() == 2")[0]


# what a row of MultiPL-E looks like, and a right answer
ROWS = {
    "js": ("function add(a, b){\n", "const assert = require('node:assert');\nassert.equal(add(2, 3), 5);\n",
           "function add(a, b) { return a + b; }"),
    "go": ("package add_test\n\nimport (\n    \"testing\"\n)\n\nfunc add(a int, b int) int {\n",
           "func TestAdd(t *testing.T) {\n    if add(2, 3) != 5 { t.Error(fmt.Sprint(\"wrong\")) }\n}\n",
           "import \"fmt\"\n\nfunc add(a int, b int) int { return a + b }\n\nfunc main() { fmt.Println(add(1, 1)) }"),
    "rs": ("fn add(a: isize, b: isize) -> isize {\n", "}\n\nfn main() {\n    assert_eq!(add(2, 3), 5);\n}\n",
           "fn add(a: isize, b: isize) -> isize { a + b }\n\nfn main() { println!(\"{}\", add(1, 1)); }"),
    "elixir": ("defmodule HumanEval do\n  def candidate(a, b), do: add(a, b)\n\n",
               "\nExUnit.start()\n\ndefmodule HumanEvalTest do\n  use ExUnit.Case, async: true\n  test 'add' do\n"
               "    assert 5 == HumanEval.candidate(2, 3)\n  end\nend\n",
               "defmodule HumanEval do\n  def add(a, b), do: a + b\nend"),
}


GO_FUNC = "\n\nfunc add(a int, b int) int { return int(math.Abs(float64(a + b))) }"
STYLES = [      # the ways models write what's around the function
    ("js", "const assert = require('assert');\nfunction add(a, b) { return a + b; }\nassert(add(1, 1) === 2);"),
    ("js", "function add(a, b) { return a + b; }\nmodule.exports = {\n  add,\n};"),
    ("js", "function add(a, b) { return a + b; }\nexport {\n  add\n};"),
    ("js", "export function add(a, b) { return a + b; }"),
    ("go", "package main\n\nimport \"math\" // for Abs()" + GO_FUNC),
    ("go", "import (\"math\"; \"sort\")" + GO_FUNC),
    ("go", "import (\n\t\"math\" // for Abs()\n\t// \"os\"\n\t/* (old) */\n\tstr \"strings\"\n)" + GO_FUNC),
    ("go", "import m \"math\"" + GO_FUNC.replace("math.", "m.")),
    # since Go 1.22 every round of a loop has its own variable, and a loop can count
    ("go", "func add(a int, b int) int {\n var p []*int\n for _, x := range []int{a, b} { p = append(p, &x) }\n"
           " for range 1 { _ = p }\n return *p[0] + *p[1] + 0*(a + b)\n}"),
]


@pytest.mark.toolchain
@needs_sandbox
@pytest.mark.parametrize("lang, answer", [(lang, row[2]) for lang, row in ROWS.items()] + STYLES)
def test_other_languages(lang, answer, ctx, monkeypatch):
    if not toolchains.locate(lang):
        pytest.skip(f"{lang} isn't on this computer")
    prompt, tests, _ = ROWS[lang]
    bench = REGISTRY[f"code_{'rust' if lang == 'rs' else lang}"]
    monkeypatch.setattr(bench, "rows", lambda _ctx: [{"name": "HumanEval_53_add", "prompt": prompt, "tests": tests}])
    item = bench.items(1, 7, ctx)[0]
    good = bench.grade(item, ModelResponse(content=f"```\n{answer}\n```"), ctx)
    assert good.score == 1, good.detail
    wrong = answer.replace("a + b", "a - b").replace("+ 0*", "+ 1 + 0*")
    assert bench.grade(item, ModelResponse(content=f"```\n{wrong}\n```"), ctx).score == 0


@pytest.mark.parametrize("lang, test, kept", [
    ("go", "        { actual: candidate(3.0, 4, 7), expected: false },\n", ""),
    ("js", "  assert.deepEqual(candidate(3.0, 4, 7),false);\n", ""),
    ("rust", "    assert_eq!(candidate(3.0, 4.0, 7.0), false);\n", ""),
    ("rust", "    assert_eq!(candidate(3.0, 4.0, 7.0), true);\n", None),
    ("elixir", "    assert false == HumanEval.candidate(3.0, 4, 7)\n", None)])
def test_a_check_that_no_answer_can_pass_is_left_out(monkeypatch, tmp_path, lang, test, kept):
    monkeypatch.setattr(languages, "read_parquet", lambda _: [{"name": "HumanEval_92_any_int", "tests": f"first\n{test}last\n"}])
    row, = REGISTRY[f"code_{lang}"].load(tmp_path)
    assert row["tests"] == f"first\n{test if kept is None else kept}last\n"


def test_code_is_refused_without_a_sandbox(ctx, monkeypatch):
    monkeypatch.setattr(sandbox, "problem", lambda: "no namespaces")
    for key in ("code_tasks", "humaneval", "mbpp", "code_js"):
        with pytest.raises(RuntimeError, match="no namespaces"):
            REGISTRY[key].ensure_data(ctx)


@pytest.mark.parametrize("key", BUILT_IN)
def test_every_benchmark_is_described(key):
    bench = REGISTRY[key]
    assert bench.category in CATEGORIES
    assert bench.name and bench.description
    assert all(HOW[key])
    assert all(key in p["counts"] for p in BUILTIN.values())


def test_nothing_is_described_that_does_not_exist():
    assert set(HOW) == set(BUILT_IN)
    assert all(set(p["counts"]) <= set(BUILT_IN) for p in BUILTIN.values())


def test_retired_benchmarks():
    assert set(RETIRED) == {"word_problems", "ifeval_lite", "tool_calls", "needle", "faithful_summary"}
    for key, r in RETIRED.items():
        assert key not in REGISTRY
        assert r.replaced_by in REGISTRY
        assert r.category in CATEGORIES


def test_half_a_cent_may_be_rounded_up(ctx):
    price = Item(id="1", messages=[], expected="271.215")
    grade = lambda x: REGISTRY["arithmetic"].grade(price, ModelResponse(content=f"ANSWER: {x}"), ctx).score  # noqa: E731
    assert [grade("271.22"), grade("271.21"), grade("271.23")] == [1, 1, 0]
