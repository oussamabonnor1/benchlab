"""Reading an answer out of a model's reply, and comparing it: most of what decides a score."""
import pytest

from benchlab.benchmarks.common import answer_text, extract_code, final_text, pick_letter
from benchlab.benchmarks.datasets import _clean_code
from benchlab.benchmarks.established import IFEVAL_RULES, _sentences
from benchlab.benchmarks.languages import _GO_IMPORT, pick_code, program_go
from benchlab.benchmarks.math_answers import math_equiv, math_extract
from benchlab.benchmarks.procedural import parse_json_loose
from benchlab.core import (
    ModelResponse,
    extract_answer,
    normalize_text,
    numbers_equal,
    parse_number,
    same_text,
    strip_thinking,
)


@pytest.mark.parametrize("reply, answer", [
    ("Let me see.\nANSWER: 42", "42"),
    ("answer: 1\nNo wait.\nFinal answer: **2**.", "2"),       # the last one counts
    ("I'll end with ANSWER: <answer>. Good.ANSWER: 42", "42"), ("ANSWER: ANSWER: (C)", "(C)"),       # also on one line
    ("So we get \\boxed{\\frac{1}{2}}", "\\frac{1}{2}"),
    ("It is **Paris**, I think", "Paris"),
    ("First line\n\nLast line.\n", "Last line"),
    ("**ANSWER**: 42", "42"), ("**ANSWER:**\n\n42", "42"), ("__Final answer__: 42", "42"),
    ("ANSWER:\n\\[\n\\boxed{42}\n\\]", "42"), ("ANSWER: \\[ 42 \\]", "42"), ("ANSWER: $$\n42\n$$", "42"),
    ("<think>ANSWER: 1</think>ANSWER: 2", "2"),
    ("<think>ANSWER: 1 and then it ran out of", ""),
    ("", ""),
])
def test_extract_answer(reply, answer):
    assert extract_answer(reply) == answer


def test_strip_thinking_keeps_what_comes_before_an_unfinished_thought():
    assert strip_thinking("Hello <think>hmm") == "Hello"


def test_reasoning_only_counts_when_there_is_no_answer():
    assert answer_text(ModelResponse(content="A", reasoning="B")) == "A"
    assert answer_text(ModelResponse(reasoning="so it is B"), tail=1) == "B"
    assert answer_text(ModelResponse()) == ""


@pytest.mark.parametrize("a, b", [
    ("Café", "cafe"), ("Zürich", "ZURICH"), ("Cactī", "cacti"), ("CO₂", "CO2"), ("Straße", "strasse"), ("The Nile.", "Nile"),
    ("ПАРИЖ", "Париж"), ("東京。", "東京"), ("C++.", "c++"), ("#1", "1"), ("−5", "-5"),
    ("1914–1918", "1914-1918"), ("≤", "≤"),
])
def test_same_text(a, b):
    assert same_text(a, b)


@pytest.mark.parametrize("a, b", [
    ("Париж", "Лондон"), ("東京", "大阪"), ("C++", "C#"), ("C", "C++"), ("≤", "≥"), ("A+", "A-"),
    ("Hepatitis A", "Hepatitis B"), ("", "Paris"), ("", ""), ("!", "?"), ("Paris", "!"),
])
def test_different_text(a, b):
    assert not same_text(a, b)


def test_pick_letter_by_the_text_of_a_latex_option():
    options = ["$2 \\mathrm{~kg}$", "$3 \\mathrm{~kg}$"]
    assert pick_letter("ANSWER: $3 \\mathrm{~kg}$", options) == pick_letter("ANSWER: 3 kg", options) == "B"


def test_normalize_text():
    assert normalize_text("  The “Café”, an old  place! ") == "cafe old place"


@pytest.mark.parametrize("reply, letter", [
    ("ANSWER: (B)", "B"), ("ANSWER: b", "B"), ("ANSWER: (B) Rome", "B"), ("ANSWER: B - Rome", "B"), ("ANSWER: B. Rome", "B"),
    ("ANSWER: Option B", "B"), ("ANSWER: option b.", "B"), ("ANSWER: Choice B: Rome", "B"), ("ANSWER: [B]", "B"),
    ("So \\boxed{\\text{B}}", "B"), ("ANSWER: $\\boxed{\\textbf{(B)}}$", "B"), ("ANSWER: \\(B\\)", "B"),
    ("The answer is B.", "B"),
    ("ANSWER: I think (B)", "B"),        # not option I
    ("ANSWER: rome", "B"),               # the option's text instead of its letter
    ("ANSWER: A few of them", ""),       # not option A
    ("Option B describes the soil", ""), ("ANSWER: <B>", "B"), ("ANSWER: <(B)>", "B"), ("ANSWER: <Rome>", "B"),
    ("ANSWER: (Z)", ""), ("ANSWER: none", ""), ("I don't know", ""), ("", ""),
])
def test_pick_letter(reply, letter):
    assert pick_letter(reply, ["Paris", "Rome", "Madrid", "", "", "", "", "", "Oslo"]) == letter


@pytest.mark.parametrize("text, number", [
    ("1,234.5", 1234.5), ("€ 12.50", 12.5), ("-3", -3), ("3/4", 0.75), ("about 7 or 8", 8), (".5", 0.5),
    ("85%", 85), ("−3", -3), ("−3/4", -0.75), ("46 (23 pairs)", 46), ("42 (6 × 7).", 42), ("0.75 (3/4)", 0.75),
    ("(46)", 46), ("The total (46)", 46), ("7 × 20 + 9 = 149", 149), ("none", None), ("9" * 400, None), (None, None),
    ("25{,}725{,}144", 25725144), ("25\\,725\\,144", 25725144), ("2 1/2", 2.5), ("-2 1/2 cups", -2.5),
    ("$2\\frac{1}{2}$", 2.5), ("4 1/2", 4.5), ("<42>", 42), ("<1/2>", 0.5),
    ("1 903 521", 1903521), ("1\u202f903\u202f521", 1903521), ("1\u00a0903\u00a0521 km", 1903521), ("100 200 300 apples", 300),
])
def test_parse_number(text, number):
    assert parse_number(text) == number


def test_numbers_equal():
    assert numbers_equal(0.1 + 0.2, 0.3)
    assert not numbers_equal(1, 1.001)
    assert not numbers_equal(None, None)


@pytest.mark.parametrize("a, b", [
    ("\\frac{1}{2}", "0.5"), ("\\frac12", "\\dfrac{1}{2}"), ("1/2", "\\frac{1}{2}"), ("10\\%", "10"),
    ("2\\sqrt{3}", "\\sqrt{12}"), ("(1, 2)", "(1,2)"), ("1,2", "2,1"), ("x=5", "5"), ("\\text{east}", "east"),
    ("90^\\circ", "90"), ("1{,}000", "1000"), ("−5", "-5"), ("2π", "2\\pi"), ("√5", "\\sqrt{5}"), ("2√5", "\\sqrt{20}"),
    ("√(x+1)", "\\sqrt{x+1}"), ("(3, π/2)", "\\left( 3, \\frac{\\pi}{2} \\right)"), ("x²", "x^2"),
    ("(−∞, 2) ∪ (3, ∞)", "(-\\infty,2)\\cup(3,\\infty)"),
    ("x = 3 or x = 5", "3,5"), ("3, 5, and 7", "3, 5, 7"), ("1+√19, 1-√19", "1 \\pm \\sqrt{19}"),
    ("1 ± √19", "1 \\pm \\sqrt{19}"), ("\\{-2, 1+\\sqrt5, 1-\\sqrt5\\}", "\\{1\\pm\\sqrt{5},-2\\}"),
    ("2\\frac{1}{2}", "\\frac{5}{2}"), ("-2\\frac12", "-2.5"), ("3 1/4", "3.25"), ("3^2\\frac{1}{2}", "4.5"),
    ("1 000/3", "\\frac{1000}{3}"), ("1\\ 005/7", "\\frac{1005}{7}"), ("5\\cdot2\\frac{1}{3}", "\\frac{10}{3}"),
])
def test_same_maths(a, b):
    assert math_equiv(a, b)


@pytest.mark.parametrize("a, b", [
    ("\\frac{1}{2}", "0.51"), ("(1,2)", "(2,1)"), ("(1,2)", "[1,2]"), ("", "0"), ("x+1", "x+2"), ("−5", "5"), ("√5", "5"),
    ("3", "3,5"), ("3,5,7", "3,5"), ("3,3", "3,5"), ("1+√19", "1 \\pm \\sqrt{19}"),
    ("9**9**9**9", "1"),                 # must not try to work this out
])
def test_different_maths(a, b):
    assert not math_equiv(a, b)


def test_unfinished_latex_does_not_hang():
    assert not math_equiv("x\\sqrt[3", "2")


@pytest.mark.parametrize("reply", [
    "\\boxed{1} no, \\boxed{\\frac{2}{3}}", "**ANSWER**: \\frac{2}{3}", "**ANSWER:**\n\\frac{2}{3}",
    "ANSWER:\n\\[\n\\boxed{\\frac{2}{3}}\n\\]", "ANSWER:\n$$\n\\frac{2}{3}\n$$",
])
def test_math_extract(reply):
    assert math_extract(reply) == "\\frac{2}{3}"


@pytest.mark.parametrize("reply, value", [
    ('{"a": 1}', {"a": 1}), ('Sure!\n```json\n{"a": [1, 2]}\n```\nAnything else?', {"a": [1, 2]}),
    ('Here it is: [1, 2] as asked', [1, 2]), ('<think>{"a": 0}</think>{"a": 1}', {"a": 1}),
])
def test_parse_json_loose(reply, value):
    assert parse_json_loose(reply) == value


@pytest.mark.parametrize("reply", ["no JSON here", '{"a": ', ""])
def test_parse_json_loose_refuses(reply):
    with pytest.raises(ValueError):
        parse_json_loose(reply)


def test_extract_code_prefers_the_block_with_the_function():
    reply = "```python\nprint('a long example of how it is used')\n```\n```python\ndef f(): pass\n```"
    assert extract_code(reply, "f") == "def f(): pass\n"
    assert extract_code("```python\ndef f(): pass", "f") == "def f(): pass"      # cut off
    assert extract_code("def f(): pass") == "def f(): pass"
    assert pick_code("```js\nlet a = 1;\n```\n```js\nfunction f() {}\n```", r"\bf\b") == "function f() {}\n"


@pytest.mark.parametrize("rule, settings, good, bad", [
    ("keywords:existence", {"keywords": ["sun", "moon"]}, "The Sun and the moon", "The sun"),
    ("keywords:forbidden_words", {"forbidden_words": ["rain"]}, "a train", "the rain"),
    ("keywords:frequency", {"keyword": "ho", "relation": "at least", "frequency": 3}, "ho ho ho", "ho ho"),
    ("keywords:letter_frequency", {"letter": "z", "let_relation": "less than", "let_frequency": 2}, "zoo", "pizza"),
    ("length_constraints:number_words", {"relation": "less than", "num_words": 4}, "one two three", "one two 3 four"),
    ("length_constraints:number_sentences", {"relation": "at least", "num_sentences": 2}, "Hi Dr. Who. Bye.",
     "Hi Dr. Who"),
    ("length_constraints:number_paragraphs", {"num_paragraphs": 2}, "one\n***\ntwo", "one\n\ntwo"),
    ("length_constraints:nth_paragraph_first_word", {"nth_paragraph": 2, "num_paragraphs": 2, "first_word": "so"},
     "Well.\n\nSo, yes.", "So.\n\nWell."),
    ("detectable_content:number_placeholders", {"num_placeholders": 2}, "[name] [city]", "[name]"),
    ("detectable_content:postscript", {"postscript_marker": "P.S."}, "Bye\nP.S. Hello", "Bye"),
    ("detectable_format:number_bullet_lists", {"num_bullets": 2}, "* a\n* b", "* a\n* b\n* c"),
    ("detectable_format:number_highlighted_sections", {"num_highlights": 2}, "*a* and **b**", "*a* and b"),
    ("detectable_format:json_format", {}, '```json\n{"a": 1}\n```', 'Here: {"a": 1}'),
    ("detectable_format:title", {}, "<<My day>>\nIt was good", "My day"),
    ("combination:two_responses", {}, "one\n******\ntwo", "one\n******\none"),
    ("combination:repeat_prompt", {"prompt_to_repeat": "Say hi"}, "Say hi\nHi", "Hi"),
    ("startend:end_checker", {"end_phrase": "The end."}, "So.\nThe end.", "The end. Bye"),
    ("startend:quotation", {}, '"Hello"', 'Hello'),
    ("change_case:capital_word_frequency", {"capital_relation": "at least", "capital_frequency": 2}, "NO WAY man",
     "NO way"),
    ("change_case:english_lowercase", {}, "the cat is in the house and it is happy",
     "The cat is in the house and it is happy"),
    ("punctuation:no_comma", {}, "a b", "a, b"),
])
def test_instruction_rules(rule, settings, good, bad):
    check = IFEVAL_RULES[rule][0]
    assert check(good, settings)
    assert not check(bad, settings)


@pytest.mark.parametrize("reply, letter", [
    ("Let's look. option A is wrong because x.\nThe correct answer is C.", "C"),
    ("I first thought the answer is A, but it has a flaw.\n\nThe correct answer is C.", "C"),
    ("ANSWER: C, because (A) is wrong", "C"), ("ANSWER: I. (A) Liability, (B) Equity", "I"),
    ("ANSWER: C, Berlin", "C"), ("ANSWER: C; Berlin", "C"), ('ANSWER: "C"', "C"),
    ("ANSWER: A, C", ""), ("ANSWER: A or C", ""), ("ANSWER: C/D", ""),
    ("ANSWER: (B), (D), (F)", ""), ("ANSWER: (B)(F)(I)", ""), ("ANSWER: (A) and (C).", ""), ("ANSWER: (C) (C)", "C"),
])
def test_pick_letter_in_prose(reply, letter):
    assert pick_letter(reply, [f"option number {i}" for i in range(9)]) == letter


@pytest.mark.parametrize("text, sentences", [
    ("it was late. we went home! was it far? no.", 4),           # an answer without capitals has sentences too
    ("we left at 5 p.m. and got home at 7 p.m. it was dark.", 1),
    ("Wait... there is more. Yes... It is late.", 3),
    ("1. Buy milk.\n2. Call J. R. Smith.\n3. Sleep.", 3),
    ("Bring No. 5, tea etc. to Mrs. Hall. \"Why?\" she asked.", 3),
    ("**Bold.** Then (this.) And that", 3), ("", 0), ("no full stop", 1),
])
def test_counting_sentences(text, sentences):
    assert _sentences(text) == sentences


def test_the_word_i_is_not_written_in_capitals():
    check, rule = IFEVAL_RULES["change_case:capital_word_frequency"][0], {"capital_relation": "less than", "capital_frequency": 2}
    assert check("I think I saw A cat. A BIG one.", rule) and not check("A VERY BIG cat", rule)


@pytest.mark.parametrize("reply, end, answer", [
    ("Could be **Friday**, but let me", "length", ""), ("So it's (B). Now check (C)", "length", ""),
    ("ANSWER: Friday\nLet me check that", "length", "Friday"), ("so \\boxed{4} and", "length", "4"), ("Friday", "stop", "Friday"),
])
def test_an_answer_that_was_cut_off_is_none(reply, end, answer):
    assert extract_answer(final_text(ModelResponse(content=reply, finish_reason=end))) == answer


def test_a_comparison_the_other_way_round_is_another_answer():
    assert not same_text("x < 3", "x > 3") and same_text("x > 3", "X > 3.")
    assert pick_letter("ANSWER: x < 3", ["x > 3", "x < 3"]) == "B"


@pytest.mark.parametrize("text, value", [("1/2 cup", 0.5), (r"$\frac{1}{2}$", 0.5), ("1/2", 0.5), ("7 × 20 + 9 = 149", 149)])
def test_parse_number_reads_fractions(text, value):
    assert parse_number(text) == value


def test_answers_that_are_brackets_keep_them():
    assert extract_answer("ANSWER: <nav>") == "<nav>" and extract_answer("ANSWER: < [ ] >") == "< [ ] >"
    assert pick_letter("ANSWER: <br>", ["<b>", "<br>", "b"]) == "B"


def test_a_sentence_can_end_in_etc():
    assert _sentences("We sell apples, pears, etc. They are fresh. Come by.") == 3
    assert _sentences("We sell apples, pears, etc. and more. Come by.") == 2


def test_the_tests_of_a_model_are_left_out_and_nothing_else():
    assert "def f" in _clean_code("s = 'a\x0cb'\ndef f(): return s\nassert f() == 1")
    assert "assert" not in _clean_code("s = 'a\x0cb'\ndef f(): return s\nassert f() == 1")


def test_a_go_import_block_cut_off_halfway_is_given_up_quickly():
    comments = "\t// needed\n" * 2000
    assert not _GO_IMPORT.findall('import (\n\t"fmt"\n' + comments)
    assert _GO_IMPORT.findall(f'import (\n\t"fmt"\n{comments})')


def test_an_import_path_is_never_read_as_a_pattern():
    """(a+)+$ against forty a's would keep a regular expression busy for years, and the whole app with it."""
    code = 'import "x/(a+)+$"\nfunc F() int { return 1 } // ' + "a" * 40
    assert "return 1" in program_go({"prompt": "package x\n\nfunc F() int {", "tests": ""}, code, "F")
