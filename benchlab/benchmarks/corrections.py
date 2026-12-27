"""Mistakes in the public question sets, found by working out by hand what many models got "wrong".

A question is never reworded and the published files stay as they are. Only what's plainly wrong is here; answers that
are a matter of opinion are left alone.
"""
from __future__ import annotations

# The right answer, where the published one is wrong
ANSWERS = {
    "gsm_plus": {
        555: "216",      # 300 balloons, 12 left: of the 288 used, one in four burst. The key lets the 12 burst too
        1288: "2080",    # 400 + 1600 + 80; the key's working says 400 * 0.2 = 200
        1633: "860",     # paid 900, sold some for 40; the key adds the 40
        1905: "6600",    # 10000 - 2000 - 1400; the key's working says 8000 - 1400 = 5600
        1999: "26",      # nothing is missing from the question
        2008: "150",     # 313 - 163; the key's working says 296 + 17 = 213
        2175: "1",       # nothing is missing: 2 bags of flour, 1 bottle of milk
    },
    "mmlu_pro": {7687: "A"},      # a ring homomorphism with kernel {0} is one to one, and Q is no ideal in R
    "bfcl": {"live_multiple_271-127-6": [{"Weather_1_GetWeather": {        # "the weather in SD, California"
        "city": ["San Diego", "San Diego, CA", "San Diego, California"], "date": ["2023-03-01"]}}]},
}
# A second option that is just as right
ALSO = {
    "mmlu_pro": {11138: "B"},     # ajiva: "non-living" is as good a translation as "non-soul"
    "faitheval": {520: "C"},      # the passage calls both coal and trees renewable
}
# Questions that can't be answered as asked: they need a table or figure that isn't there, or "no tool fits" and one does
LEFT_OUT = {
    "mmlu_pro": {481, 7312, 7377, 9229, 9847},
    "bfcl": {"irrelevance_180"},
}


def answer(bench: str, question, published):
    return ANSWERS.get(bench, {}).get(question, published)


def also(bench: str, question) -> dict:
    """For the question's meta: {"also": letter}, or nothing."""
    letter = ALSO.get(bench, {}).get(question)
    return {"also": letter} if letter else {}


def left_out(bench: str, question) -> bool:
    return question in LEFT_OUT.get(bench, ())
