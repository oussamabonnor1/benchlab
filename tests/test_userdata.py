"""Your own benchmarks and your edits: kept as saved, or refused with a message that says what is wrong."""
import json

import pytest

from benchlab import benchmarks, userdata  # noqa: F401  (benchmarks: registers them)
from benchlab.core import REGISTRY, RETIRED, ModelResponse, RunContext

BAD_KEYS = ["../evil", "a/b", "/etc/passwd", "..", "", "Upper", "a.json", "a" * 49, "a\n", None, 3]
EMPTY = {"exclude": [], "edits": {}}


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    """custom/ and data/ in a folder of the test's own."""
    monkeypatch.setattr(userdata, "BENCH_DIR", tmp_path / "custom" / "benchmarks")
    monkeypatch.setattr(userdata, "OVR_DIR", tmp_path / "custom" / "overrides")
    (tmp_path / "data").mkdir()
    yield
    for f in userdata.BENCH_DIR.glob("*"):
        f.unlink()
    userdata.load_custom()


@pytest.fixture
def data(tmp_path):
    return tmp_path / "data"


@pytest.fixture
def ctx(data):
    return RunContext(data_dir=data, profile={"web_max": 10, "needle_sizes": [2000]})


def spec(**changes) -> dict:
    return {"name": "Capitals", "category": "knowledge", "grader": "alias",
            "items": [{"question": "Capital of France?", "answer": ["Paris"]},
                      {"question": "Capital of Italy?", "answer": ["Rome", "Roma"]}], **changes}


def write(folder, name: str, content) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(content if isinstance(content, str) else json.dumps(content))


# ---------------------------------------------------------------------------
# Your own benchmarks
# ---------------------------------------------------------------------------

def test_round_trip(data, ctx):
    key = userdata.save_custom(spec(), data)
    assert key == "my_capitals"
    assert userdata.is_custom(key)
    assert [it["id"] for it in userdata.custom_spec(key)["items"]] == ["q1", "q2"]
    assert userdata.load_custom() == []

    bench = REGISTRY[key]
    item = next(it for it in bench.items(None, 1, ctx) if it.id == "q2")
    assert bench.grade(item, ModelResponse(content="ANSWER: roma"), ctx).score == 1
    assert bench.grade(item, ModelResponse(content="ANSWER: Paris"), ctx).score == 0

    userdata.delete_custom(key)
    assert key not in REGISTRY
    assert not list(userdata.BENCH_DIR.iterdir())


def test_saving_again_changes_it_and_a_new_one_gets_its_own_key(data):
    key = userdata.save_custom(spec(), data)
    assert userdata.save_custom({**userdata.custom_spec(key), "description": "new"}, data) == key
    assert REGISTRY[key].description == "new"
    assert userdata.save_custom(spec(description="another"), data) == "my_capitals_2"
    assert REGISTRY[key].description == "new"


@pytest.mark.parametrize("grader, item, right, wrong", [
    ("number", {"answer": "1000"}, "ANSWER: 1,000", "ANSWER: 100"),
    ("choice", {"choices": ["x", "y"], "answer": "B"}, "ANSWER: B", "ANSWER: A"),
    ("choice", {"choices": ["x", "y"], "answer": "(B)"}, "ANSWER: B", "ANSWER: A"),
    ("choice", {"choices": ["x", "why"], "answer": "B"}, "ANSWER: Why", "ANSWER: who"),
    ("alias", {"answer": ["Париж"]}, "ANSWER: париж", "ANSWER: Лондон"),
    ("alias", {"answer": ["C++"]}, "ANSWER: C++", "ANSWER: C#"),
    ("alias", {"answer": ["Zürich"]}, "The city is **Zurich**", ""),
    ("alias", {"answer": ["≤"]}, "ANSWER: ≤", "ANSWER: ≥"),
    ("alias", {"answer": ["Hepatitis A"]}, "ANSWER: hepatitis A", "ANSWER: hepatitis B"),
    ("regex", {"answer": [r"\d*"]}, "ANSWER: 1984", ""),
    ("contains", {"answer": ["blue"]}, "The sky is Blue today", "It is red"),
    ("regex", {"answer": [r"^\d{4}$"]}, "ANSWER: 1984", "ANSWER: 84"),
    ("regex", {"answer": ["("]}, None, "ANSWER: ("),              # a broken pattern is no crash
])
def test_graders(grader, item, right, wrong, data, ctx):
    bench = REGISTRY[userdata.save_custom(spec(grader=grader, items=[{"question": "?", **item}]), data)]
    [it] = bench.items(None, 1, ctx)
    assert right is None or bench.grade(it, ModelResponse(content=right), ctx).score == 1
    assert bench.grade(it, ModelResponse(content=wrong), ctx).score == 0


@pytest.mark.parametrize("changes, message", [
    ({"grader": "magic"}, "unknown grader"), ({"grader": "bench:nothing"}, "unknown grader"),
    ({"grader": ["alias"]}, "grader must be text"), ({"category": "cooking"}, "category"),
    ({"items": "q1"}, "items must be a list"), ({"items": ["q1"]}, "question 1 must be an object"),
    ({"items": [{"question": 5}]}, "question 1: question must be text"),
    ({"items": [{"question": "?", "choices": ["x"] * 27}]}, "more than 26 options"),
    ({"max_tokens": "many"}, "max_tokens"),
    ({"grader": "bench:calendar", "items": [{"question": "?"}]}, "question 1 has no messages"),
])
def test_bad_benchmarks_are_refused(changes, message, data):
    with pytest.raises(ValueError, match=message):
        userdata.save_custom(spec(**changes), data)
    assert not userdata.BENCH_DIR.exists()


@pytest.mark.parametrize("key", [k for k in BAD_KEYS if k] + ["calendar", next(iter(RETIRED))])
def test_bad_or_taken_keys_are_refused(key, data):
    with pytest.raises(ValueError):
        userdata.save_custom(spec(key=key), data)


def test_files_that_cannot_be_used_are_reported(data):
    userdata.save_custom(spec(), data)
    write(userdata.BENCH_DIR, "broken.json", "{")
    write(userdata.BENCH_DIR, "a_list.json", [1])
    write(userdata.BENCH_DIR, "renamed.json", spec(key="something_else"))
    write(userdata.BENCH_DIR, "calendar.json", spec(key="calendar"))
    write(userdata.BENCH_DIR, "gone.json", spec(key="gone", grader="bench:needle"))
    write(userdata.OVR_DIR, "arc.json", {"exclude": "all"})
    problems = userdata.load_custom()
    assert len(problems) == 6
    assert all(any(name in p for p in problems) for name in ("broken", "a_list", "renamed", "calendar", "gone", "arc"))
    assert userdata.is_custom("my_capitals")
    assert not userdata.is_custom("calendar")


# ---------------------------------------------------------------------------
# Copies of built-in benchmarks
# ---------------------------------------------------------------------------

def test_copy_is_graded_like_the_original(ctx):
    key = userdata.copy_builtin("json_extract", "", 3, 7, ctx)
    originals = REGISTRY["json_extract"].items(3, 7, ctx)
    copies = REGISTRY[key].items(None, 1, ctx)
    assert copies == originals
    assert REGISTRY[key].grade(copies[0], ModelResponse(content=json.dumps(copies[0].expected)), ctx).score == 1

    second = userdata.copy_builtin(key, "", None, 7, ctx)       # a copy of the copy
    userdata.delete_custom(key)
    assert REGISTRY[second].items(None, 1, ctx) == originals


def test_copy_needs_a_number_for_endless_benchmarks(ctx):
    with pytest.raises(ValueError, match="how many"):
        userdata.copy_builtin("calendar", "", None, 7, ctx)
    with pytest.raises(ValueError, match="no benchmark"):
        userdata.copy_builtin("nothing", "", 1, 7, ctx)


def picture_spec(name) -> dict:
    return spec(grader="bench:mmstar", category="vision",
                items=[{"messages": [{"role": "user", "content": "What is this?"}], "expected": "A", "images": [name]}])


def test_pictures_are_kept_relative_to_the_data_folder(data, ctx):
    (data / "pics").mkdir()
    (data / "pics" / "1.png").write_bytes(b"png")
    for name in ("pics/1.png", str(data / "pics" / "1.png")):
        key = userdata.save_custom(picture_spec(name), data)
        assert userdata.custom_spec(key)["items"][0]["images"] == ["pics/1.png"]
        assert REGISTRY[key].items(None, 1, ctx)[0].images == [str(data / "pics" / "1.png")]


@pytest.mark.parametrize("name", ["../secret.toml", "/etc/passwd", "link", "pics/../../secret.toml", "missing.png", 5])
def test_pictures_from_elsewhere_are_refused(name, data, ctx, tmp_path):
    (tmp_path / "secret.toml").write_text("key")
    (data / "link").symlink_to(tmp_path / "secret.toml")
    with pytest.raises(ValueError):
        userdata.save_custom(picture_spec(name), data)
    if isinstance(name, str):        # a file written by hand isn't trusted either
        write(userdata.BENCH_DIR, "mine.json", {**picture_spec(name), "key": "mine"})
        assert userdata.load_custom() == []
        with pytest.raises(ValueError):
            REGISTRY["mine"].items(None, 1, ctx)


# ---------------------------------------------------------------------------
# Changes to built-in benchmarks
# ---------------------------------------------------------------------------

def test_changes_are_applied_and_undone(ctx):
    before = userdata.get_items(REGISTRY["trivia"], 5, 7, ctx)
    out, edited = before[0].id, before[1].id
    changes = {"exclude": [out], "edits": {edited: {"prompt": "New question", "expected": ["New"]}}}
    userdata.save_overrides("trivia", changes)
    assert userdata.overrides("trivia") == changes

    after = userdata.get_items(REGISTRY["trivia"], 5, 7, ctx)
    assert len(after) == 5
    assert [it.id for it in after[:4]] == [it.id for it in before[1:]]
    assert (userdata.prompt_of(after[0]), after[0].expected) == ("New question", ["New"])

    userdata.save_overrides("trivia", EMPTY)
    assert not list(userdata.OVR_DIR.iterdir())
    assert userdata.get_items(REGISTRY["trivia"], 5, 7, ctx) == before


@pytest.mark.parametrize("key", BAD_KEYS)
def test_keys_cannot_leave_the_folder(key):
    for use in (lambda: userdata.save_overrides(key, {"exclude": ["x"], "edits": {}}),
                lambda: userdata.save_overrides(key, EMPTY), lambda: userdata.delete_custom(key)):
        with pytest.raises(ValueError, match="key"):
            use()


def test_changes_to_unknown_questions_are_refused():
    known = ["t1", "t2"]
    userdata.save_overrides("trivia", {"exclude": ["t1"], "edits": {}}, known)
    for bad in ({"exclude": ["t9"], "edits": {}}, {"exclude": [], "edits": {"t9": {"prompt": "?"}}}):
        with pytest.raises(ValueError, match="t9"):
            userdata.save_overrides("trivia", bad, known)
    userdata.save_overrides("trivia", {"exclude": ["t1", "t2"], "edits": {}}, ["t2"])     # t1 was there already


def test_a_question_must_be_text():
    with pytest.raises(ValueError, match="must be text"):
        userdata.save_overrides("trivia", {"exclude": [], "edits": {"t1": {"prompt": None}}})


@pytest.mark.parametrize("content", ["{", "[]", '{"exclude": "t1"}', '{"exclude": [1]}', '{"edits": []}',
                                     '{"edits": {"t1": 1}}', '{"edits": {"t1": {"prompt": 1}}}'])
def test_broken_changes_file(content, ctx):
    write(userdata.OVR_DIR, "trivia.json", content)
    assert userdata.overrides("trivia") == EMPTY                                  # can still be looked at
    with pytest.raises(ValueError, match=r"trivia\.json"):
        userdata.get_items(REGISTRY["trivia"], 5, 7, ctx)                          # but not run as if unchanged
    with pytest.raises(ValueError, match=r"trivia\.json"):
        userdata.save_overrides("trivia", {"exclude": ["t1"], "edits": {}})        # nor overwritten
    userdata.save_overrides("trivia", EMPTY)                                      # except by a reset
    assert userdata.get_items(REGISTRY["trivia"], 5, 7, ctx)
