import time

import pytest

from benchlab import hardware
from benchlab.config import BackendConfig
from benchlab.export import _md, to_html, to_markdown
from benchlab.report import summarize


def answer(bench="gsm8k", item="1", score=1.0, created=1.0, **more):
    return {"bench": bench, "item_id": item, "qhash": 1, "score": score, "created": created, "error": None,
            "completion_tokens": 100, "total_time": 2.0, "ttft": 1.0, "thought": 0, **more}


def test_an_old_test_makes_way_for_the_one_that_replaced_it():
    assert summarize([answer("needle", score=0), answer("ruler")])["use_cases"]["documents"]["score"] == 1


def test_an_old_test_stands_in_until_then():
    card = summarize([answer("needle", score=0.5)])
    assert card["use_cases"]["documents"]["score"] == card["overall"] == 0.5
    assert card["benchmarks"]["needle"]["name"] == "Long-context retrieval"


def test_speed_leaves_out_failures_and_waiting_time():
    card = summarize([answer(), answer(item="2", error="x", total_time=99)])
    assert card["speed"]["tokens_per_sec"] == 100 and card["speed"]["errors"] == 1


def test_an_answer_in_one_piece_says_nothing_about_speed():
    assert summarize([answer(), answer(item="2", ttft=2.0), answer(item="3", ttft=1.999)])["speed"]["tokens_per_sec"] == 100


def test_energy_survives_a_failed_measurement(monkeypatch):
    replies = iter([[["1000", "50", "100"]], [], [["3000", "70", "300"]]])
    monkeypatch.setattr(hardware, "_nvidia", lambda *fields: next(replies, []))
    monkeypatch.setattr(hardware, "detect", dict)
    with hardware.GpuSampler(here=True, interval=0.01) as gpu:
        time.sleep(0.2)
    gpu._started, gpu._ended = 0, 3600
    used = gpu.summary()
    assert (used["gpu_energy_wh"], used["gpu_peak_mem_mb"], used["gpu_avg_util"]) == (200, 3000, 60)


def test_names_stay_text_in_markdown():
    assert _md("a/<img src=x>|b") == r"a/\<img src=x>\|b"


def test_short_hardware_names():
    assert hardware.short({"gpu": "NVIDIA GeForce RTX 4060 Ti", "gpu_memory_gb": 8, "ram_gb": 64,
                           "cpu": "AMD Ryzen 9 5950X 16-Core Processor"}) == "RTX 4060 Ti 8 GB · Ryzen 9 5950X · 64 GB"
    assert hardware.short({"cpu": "Intel(R) Core(TM) i7-12700K CPU @ 3.60GHz"}) == "i7-12700K"
    assert hardware.short({}) == ""


@pytest.mark.parametrize("cards, gpu, memory", [
    ([["RTX 4090", "24576"], ["RTX 4090", "24576"]], "2 × RTX 4090", 48),
    ([["RTX 4090", "24576"], ["RTX 3060", "12288"]], "RTX 4090 + RTX 3060", 36),
])
def test_several_graphics_cards(monkeypatch, cards, gpu, memory):
    monkeypatch.setattr(hardware, "_nvidia", lambda *fields: cards)
    found = hardware.detect.__wrapped__()
    assert (found["gpu"], found["gpu_memory_gb"]) == (gpu, memory)


def test_a_server_elsewhere_never_gets_this_computers_hardware():
    here, there = BackendConfig("a", "openai", "http://localhost:1"), BackendConfig("b", "openai", "http://192.0.2.7:1")
    assert hardware.of_server(here, {"gpu": "RTX 9"})["gpu"] == "RTX 9"
    assert hardware.of_server(there, {"gpu": "RTX 9"}) == {"label": "192.0.2.7"}
    there.hardware = {"gpu": "2 × RTX 4090"}
    assert hardware.of_server(there, {"gpu": "RTX 9"}) == {"gpu": "2 × RTX 4090"}


def test_right_wrong_and_partly():
    answers = [answer(item=str(i), score=s) for i, s in enumerate((1, 0, 0, 0.5))]
    speed = summarize([*answers, answer(item="9", score=0, error="x")])["speed"]
    assert (speed["wrong"], speed["partly"], speed["errors"]) == (2, 1, 1)


def test_failed_requests_do_not_count_as_wrong():
    rows = [answer(item=str(i)) for i in range(5)] + [answer(item=str(i), score=0.0, error="HTTP 500") for i in range(5, 10)]
    card = summarize(rows)
    assert (card["benchmarks"]["gsm8k"]["score"], card["benchmarks"]["gsm8k"]["n"]) == (1.0, 5)
    assert card["speed"]["errors"] == 5
    assert "gsm8k" not in summarize(rows[5:])["benchmarks"]


def test_exports_do_not_tell_where_a_model_file_is():
    card = {**summarize([answer()]), "model": "/home/someone/models/some-model.gguf", "status": "done", "info": {}}
    run = {"id": 1, "created": 1.0, "profile": "light", "thinking": "off", "backend": "local", "seed": 5, "hardware": {}}
    for text in (to_html({"run": run, "models": [card]}), to_markdown({"run": run, "models": [card]})):
        assert "some-model" in text and "someone" not in text and "Easy" in text
