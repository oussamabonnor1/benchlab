"""RULER: long documents, generated from NVIDIA's published recipe (nothing is downloaded).

The recipe, the filler text, the needle sentence and the prompts follow github.com/NVIDIA/RULER (Apache License 2.0),
changed here: see CREDITS.md.
"""
from __future__ import annotations

import re
from itertools import pairwise

from ..core import Benchmark, Grade, Item, rng_for, user
from .common import answer_text

_ADJ = ("quiet ancient bright careful distant gentle hidden modern narrow patient rapid silent steady tiny vast bitter "
        "clever dusty eager frozen golden hollow icy jolly keen lonely misty noble odd proud rustic sturdy "
        "tidy").split()
_NOUN = ("river engineer garden library merchant orchard painter harbour village teacher museum valley bridge castle "
         "desert ember falcon glacier hammer island jacket kettle lantern meadow needle ocean pepper quarry ribbon "
         "saddle temple umbrella violin window yacht").split()
_VERB = "visited described repaired admired studied crossed photographed mapped sketched followed".split()
_PLACE = ["the northern hills", "the old market", "the coastal road", "the city archive", "the eastern station",
          "the town square"]
_SYL = ("ba be bo da de do fa fe ga go ka ke ko la le lo ma me mo na ne no pa pe po ra re ro sa se so ta te to va ve "
        "vo za zo").split()

RULER_TASKS = ["several keys", "one key, several values", "several questions", "follow the variables",
               "most common words", "most frequent codes"]


def _est(text: str) -> int:
    """Rough token count: digits are usually one token each, words a little more than one. Decides how long the texts
    get, so changing it (or using approx_tokens) would change the questions."""
    return len(re.findall(r"\d", text)) + int(len(re.sub(r"\d", "", text)) / 4.3)


class Ruler(Benchmark):
    key = "ruler"
    name = "RULER (long documents)"
    category = "longctx"
    description = "Find and combine facts in long texts."
    reference = ("Hsieh et al., 'RULER: What's the Real Context Size of Your Long-Context Language Models?' "
                 "(NVIDIA, 2024)")
    default_max_tokens = 1024

    def items(self, n, seed, ctx):
        r = rng_for(self.key, seed)
        sizes = ctx.profile.get("needle_sizes", [2000, 8000])
        out = []
        for i in range(n):
            t = i % len(RULER_TASKS)
            size = sizes[(i // len(RULER_TASKS) + t) % len(sizes)]
            body, ask, want = getattr(self, f"_task{t}")(r, size)
            prompt = (f"{body}\n\n{ask}\n"
                      "Finish with one final line: ANSWER: followed by the answer(s), separated by commas.")
            out.append(Item(id=f"{seed}-{i}-{size}", messages=user(prompt), expected=want,
                            meta={"tokens": size, "task": RULER_TASKS[t]}, max_tokens=self.default_max_tokens,
                            context_tokens=int(size * 1.3) + 200))
        return out

    # --- magic numbers (multi-key / multi-value / multi-query needles)
    @staticmethod
    def _keys(r, k):
        names = [f"{a}-{b}" for a in _ADJ for b in _NOUN]
        return r.sample(names + [f"{name}-{n}" for n in range(2, 2 + (k - 1) // len(names)) for name in names], k)

    @staticmethod
    def _needle(key, val):
        return f"One of the special magic numbers for {key} is: {val}."

    @staticmethod
    def _filler(r, size, needles):
        s, used = [], 0
        while used < size:
            line = (f"The {r.choice(_ADJ)} {r.choice(_NOUN)} {r.choice(_VERB)} the {r.choice(_ADJ)} {r.choice(_NOUN)} "
                    f"near {r.choice(_PLACE)}.")
            s.append(line)
            used += _est(line)
        for nd in needles:
            s.insert(r.randrange(len(s)), nd)
        return " ".join(s)

    @staticmethod
    def _wrap(doc):
        return ("Some special magic numbers are hidden within the following text. Memorise them: I will ask about them "
                f"afterwards.\n\n<text>\n{doc}\n</text>")

    def _task0(self, r, size):          # the whole text is needles; one is asked for
        per = _est(self._needle("careful-lantern", 1234567))
        keys = self._keys(r, max(8, size // per))
        vals = r.sample(range(1000000, 9999999), len(keys))
        q = r.randrange(len(keys))
        return (self._wrap("\n".join(self._needle(k, v) for k, v in zip(keys, vals))),
                f"What is the special magic number for {keys[q]} in the text above?", [str(vals[q])])

    def _task1(self, r, size):          # one key has 4 numbers, 3 other keys are decoys
        k = self._keys(r, 4)
        vals = [str(v) for v in r.sample(range(1000000, 9999999), 7)]
        needles = [self._needle(k[0], v) for v in vals[:4]] + [self._needle(a, v) for a, v in zip(k[1:], vals[4:])]
        return (self._wrap(self._filler(r, size, needles)),
                f"What are all the special magic numbers for {k[0]} in the text above?", vals[:4])

    def _task2(self, r, size):          # 4 keys asked for, 4 decoys
        k = self._keys(r, 8)
        vals = [str(v) for v in r.sample(range(1000000, 9999999), 8)]
        return (self._wrap(self._filler(r, size, [self._needle(a, v) for a, v in zip(k, vals)])),
                f"What are the special magic numbers for {', '.join(k[:3])} and {k[3]} in the text above?", vals[:4])

    def _task3(self, r, size):          # variable tracking: X1 = 123, X2 = X1, ... two chains
        names = set()
        while len(names) < 10:
            names.add("".join(r.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(5)))
        names = sorted(names)
        r.shuffle(names)
        v = r.sample(range(10000, 99999), 2)
        chains = [[f"VAR {c[0]} = {val}"] + [f"VAR {b} = VAR {a}" for a, b in pairwise(c)]
                  for c, val in ((names[:5], v[0]), (names[5:], v[1]))]
        base = "The grass is green. The sky is blue. The sun is yellow. Here we go. There and back again."
        s, used = [], 0
        while used < size:
            s.append(base)
            used += _est(base)
        spots = sorted(r.sample(range(len(s)), 10))
        order = [0] * 5 + [1] * 5
        r.shuffle(order)
        for at, which in sorted(zip(spots, order), reverse=True):   # from the end, so each chain stays in order
            s.insert(at, chains[which].pop())
        return ("Memorise and track the chain(s) of variable assignment hidden in the following text.\n\n<text>\n"
                + "\n".join(s) + "\n</text>",
                f"Find all variables that are assigned the value {v[0]} in the text above, directly or through another "
                "variable.",
                names[:5])

    @staticmethod
    def _word(r, syl=3):
        return "".join(r.choice(_SYL) for _ in range(syl))

    def _task4(self, r, size):          # common words extraction: 10 words come up 30x, the rest 3x
        common_n, rare_n = 10, 2
        per = 5.5                       # tokens per numbered made-up word
        reps = min(30, max(8, int(size / per / 25)))
        rare = max(20, int((size / per - common_n * reps) / rare_n))
        words = set()
        while len(words) < common_n + rare:
            words.add(self._word(r))
        words = sorted(words)
        r.shuffle(words)
        seq = words[:common_n] * reps + words[common_n:] * rare_n
        r.shuffle(seq)
        return ("Below is a numbered list of made-up words. Some come up much more often than others. Memorise the "
                "ones that come up most.\n\n<list>\n"
                + " ".join(f"{i}. {w}" for i, w in enumerate(seq, 1)) + "\n</list>",
                "What are the 10 most common words in the list above?", words[:common_n])

    def _task5(self, r, size):          # frequent words extraction: Zipf-distributed codes, name the top 3
        total = int(size / 3.2)
        codes = set()
        while len(codes) < 400:
            codes.add("".join(r.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(6)))
        codes = sorted(codes)
        r.shuffle(codes)
        z = sum(1 / k ** 2 for k in range(1, 401))
        seq = []
        for k, c in enumerate(codes, 1):
            seq += [c if k > 1 else "...."] * max(1, round(total / (k * k * z)))
        r.shuffle(seq)
        return ("Read the following coded text and keep track of how often each coded word comes up. Ignore the dots.\n"
                "\n<text>\n" + " ".join(seq) + "\n</text>",
                "What are the three most frequent coded words in the text above?", codes[1:4])

    def grade(self, item, resp, ctx):
        text = answer_text(resp)
        lines = re.findall(r"answer\s*[:：]\s*(.*(?:\n(?!\s*\n).*)*)", text.replace("*", ""), re.I)
        ans = (lines[-1] if lines else text[-600:]).strip()
        got = set(re.findall(r"\d{5,}|[A-Za-z]{4,}", re.sub(r"(?<=\d),(?=\d{3}\b)", "", ans)))
        low = {g.lower() for g in got}
        want = [w.lower() for w in item.expected]
        hits = sum(w in low for w in want)
        t = item.meta["task"]
        extra = 0                      # listing everything must not score
        if t in ("most common words", "most frequent codes"):
            listed = item.messages[-1]["content"].partition("\n<")[2].partition("\n</")[0]
            extra = len((low & set(re.findall(r"[a-z]{6}", listed))) - set(want))
        if t in ("follow the variables", "one key, several values", "several questions", "several keys"):
            shape = r"[A-Z]{5}" if t == "follow the variables" else r"\d{7}"
            extra = len({g for g in got if re.fullmatch(shape, g)} - set(item.expected))
        score = hits / max(len(want), hits + extra)
        found = f"found {hits} of {len(want)}" + (f", plus {extra} wrong" if extra else "")
        return Grade(score, f"{t}, {item.meta['tokens'] // 1000}k tokens: {found}; expected "
                            f"{', '.join(item.expected)}, got {ans[:200] or '(nothing)'}", ans[:200])
