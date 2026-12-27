"""Procedurally generated benchmarks.

Every item is generated from a seed with the correct answer computed in Python, so these
cannot have leaked into a model's training data (the idea behind GSM-Symbolic, LiveBench and
DyVal). Change the seed to get a brand-new test set of the same difficulty.
"""
from __future__ import annotations

import calendar as _cal
import datetime as dt
import itertools
import json
import re
from fractions import Fraction

from ..core import (
    ANSWER_INSTRUCTION,
    Benchmark,
    Grade,
    Item,
    ModelResponse,
    extract_answer,
    normalize_text,
    numbers_equal,
    parse_number,
    rng_for,
    strip_thinking,
    user,
    without_brackets,
)
from .common import compared, final_text

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = list(_cal.month_name)[1:]
FIRST_NAMES = ["Aisha", "Bruno", "Chloe", "Dmitri", "Elena", "Farid", "Grace", "Hiro", "Ines", "Jamal", "Keiko",
               "Liam", "Maya", "Nikos", "Olu", "Priya", "Quinn", "Rosa", "Sven", "Tara", "Umar", "Vera", "Wes",
               "Ximena", "Yusuf", "Zoe", "Aoife", "Ciaran", "Niamh", "Oisin"]


def _answer(resp: ModelResponse) -> str:
    return extract_answer(final_text(resp, 600, raw=True))


def _yes_no(ans: str) -> str:
    m = re.match(r"(yes|no)\b", normalize_text(ans))      # not "None" or "Not enough information"
    return m[1].capitalize() if m else ""


def _ordinal(n: int) -> str:
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def _fmt_date(d: dt.date, style: int) -> str:
    m = MONTHS[d.month - 1]
    return [
        f"the {_ordinal(d.day)} of {m}, {d.year}",
        f"{m} {d.day}, {d.year}",
        f"{d.day} {m} {d.year}",
        d.isoformat(),
    ][style % 4]


def _rand_date(r, lo=1600, hi=2150) -> dt.date:
    start = dt.date(lo, 1, 1).toordinal()
    end = dt.date(hi, 12, 31).toordinal()
    return dt.date.fromordinal(r.randint(start, end))


_DATE_PATTERNS = [
    (re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})"), lambda m: (int(m[1]), int(m[2]), int(m[3]))),
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?(?:\s+of)?\s+([A-Za-z]+),?\s+(\d{4})"),
     lambda m: (int(m[3]), _month_num(m[2]), int(m[1]))),
    (re.compile(r"([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})"),
     lambda m: (int(m[3]), _month_num(m[1]), int(m[2]))),
]


def _month_num(name: str) -> int:
    name = name.lower()[:3]
    for i, m in enumerate(MONTHS):
        if m.lower()[:3] == name:
            return i + 1
    return 0


def parse_date(s: str) -> dt.date | None:
    for pat, conv in _DATE_PATTERNS:
        for m in pat.finditer(s):
            try:
                y, mo, d = conv(m)
                return dt.date(y, mo, d)
            except (ValueError, TypeError):
                continue
    return None


# ---------------------------------------------------------------------------
# Calendar: day of the week
# ---------------------------------------------------------------------------


class Calendar(Benchmark):
    key = "calendar"
    name = "Day of the week"
    category = "reasoning"
    description = "Which weekday a random date fell on."
    reference = "Procedural; Gregorian calendar computed with Python's datetime"
    default_max_tokens = 1024

    def items(self, n, seed, ctx):
        r = rng_for(self.key, seed)
        out = []
        for i in range(n):
            d = _rand_date(r)
            past = d < dt.date(2026, 1, 1)
            q = f"What day of the week {'was' if past else 'will be'} {_fmt_date(d, r.randint(0, 3))}?"
            out.append(Item(id=f"{seed}-{i}", messages=user(f"{q}\n{ANSWER_INSTRUCTION} (just the weekday)"),
                            expected=WEEKDAYS[d.weekday()], meta={"date": d.isoformat()},
                            max_tokens=self.default_max_tokens))
        return out

    def grade(self, item, resp, ctx):
        ans = _answer(resp)
        found = {w for w in WEEKDAYS if re.search(rf"\b{w[:3]}", ans, re.I)}
        return compared(found == {item.expected}, item.expected, ans)


# ---------------------------------------------------------------------------
# Date arithmetic
# ---------------------------------------------------------------------------


class DateMath(Benchmark):
    key = "date_math"
    name = "Date arithmetic"
    category = "reasoning"
    description = "Days between dates, leap years, the 3rd Tuesday of a month."
    reference = "Procedural; inspired by BIG-Bench 'date_understanding'"
    default_max_tokens = 1536

    def items(self, n, seed, ctx):
        r = rng_for(self.key, seed)
        out = []
        for i in range(n):
            kind = i % 4
            if kind == 0:
                d = _rand_date(r, 1950, 2080)
                k = r.choice([r.randint(10, 120), r.randint(200, 1000)])
                sign = r.choice([1, -1])
                target = d + dt.timedelta(days=sign * k)
                q = (f"What is the date {k} days {'after' if sign > 0 else 'before'} {_fmt_date(d, r.randint(0, 2))}? "
                     "Give the date as YYYY-MM-DD.")
                exp, typ = target.isoformat(), "date"
            elif kind == 1:
                a = _rand_date(r, 1950, 2080)
                b = a + dt.timedelta(days=r.randint(15, 2000))
                q = (f"How many days are there from {_fmt_date(a, r.randint(0, 2))} to "
                     f"{_fmt_date(b, r.randint(0, 2))}? "
                     "(Count the difference, e.g. from 1 March to 3 March is 2 days.)")
                exp, typ = str((b - a).days), "number"
            elif kind == 2:
                y = r.choice([r.randint(1600, 2400) // 100 * 100, r.randint(1601, 2399)])
                if r.random() < 0.4:
                    y = y // 4 * 4
                q = f"Is the year {y} a leap year in the Gregorian calendar? Answer Yes or No."
                exp, typ = ("Yes" if _cal.isleap(y) else "No"), "yesno"
            else:
                y, m = r.randint(2000, 2060), r.randint(1, 12)
                wd = r.randint(0, 6)
                nth = r.randint(1, 4)
                days = [d for d in range(1, _cal.monthrange(y, m)[1] + 1) if dt.date(y, m, d).weekday() == wd]
                target = dt.date(y, m, days[nth - 1])
                q = (f"What is the date of the {_ordinal(nth)} {WEEKDAYS[wd]} of {MONTHS[m - 1]} {y}? "
                     "Give the date as YYYY-MM-DD.")
                exp, typ = target.isoformat(), "date"
            out.append(Item(id=f"{seed}-{i}", messages=user(f"{q}\n{ANSWER_INSTRUCTION}"), expected=exp,
                            meta={"type": typ}, max_tokens=self.default_max_tokens))
        return out

    def grade(self, item, resp, ctx):
        ans = _answer(resp)
        typ = item.meta["type"]
        if typ == "date":
            d = parse_date(ans)
            ok = d is not None and d.isoformat() == item.expected
        elif typ == "number":
            ok = numbers_equal(parse_number(ans), float(item.expected))
        else:
            ok = _yes_no(ans) == item.expected
        return compared(ok, item.expected, ans)


# ---------------------------------------------------------------------------
# Arithmetic
# ---------------------------------------------------------------------------


class Arithmetic(Benchmark):
    key = "arithmetic"
    name = "Arithmetic"
    category = "math"
    description = "Exact multiplication, percentages and unit conversions."
    reference = "Procedural"
    default_max_tokens = 1536

    def items(self, n, seed, ctx):
        r = rng_for(self.key, seed)
        out = []
        for i in range(n):
            kind = i % 5
            if kind == 0:
                a, b = r.randint(100, 9999), r.randint(100, 9999)
                q, exp = f"What is {a:,} × {b:,}?", Fraction(a * b)
            elif kind == 1:
                a, b, c, d, e = (r.randint(2, 40) for _ in range(5))
                expr = f"{a} + {b} * ({c} - {d}) - {e * 2} / 2"
                exp = Fraction(a) + b * (c - d) - Fraction(e * 2, 2)
                q = f"Evaluate: {expr}"
            elif kind == 2:
                p = r.choice([5, 12.5, 15, 17.5, 22, 35, 7.5, 2.5])
                base = r.randint(8, 400) * 40
                q, exp = f"What is {p}% of {base:,}?", Fraction(str(p)) * base / 100
            elif kind == 3:
                h, m, s = r.randint(1, 9), r.randint(0, 59), r.randint(0, 59)
                q = f"How many seconds are in {h} hours, {m} minutes and {s} seconds?"
                exp = Fraction(h * 3600 + m * 60 + s)
            else:
                price = r.randint(20, 500)
                disc = r.choice([10, 15, 20, 25, 30])
                vat = r.choice([20, 23, 21, 19])
                exp = Fraction(price) * (100 - disc) / 100 * (100 + vat) / 100
                q = (f"An item costs €{price}. It is discounted by {disc}%, and then {vat}% VAT is added to the "
                     f"discounted price. What is the final price in euros? (exact, to the cent)")
            out.append(Item(id=f"{seed}-{i}", messages=user(f"{q}\n{ANSWER_INSTRUCTION} (just the number)"),
                            expected=str(float(exp)), max_tokens=self.default_max_tokens))
        return out

    def grade(self, item, resp, ctx):
        ans = _answer(resp)
        got = parse_number(ans)
        ok = numbers_equal(got, float(item.expected), rel=1e-9) or (
            got is not None and abs(got - float(item.expected)) < 0.005 + 1e-9)      # half a cent may be rounded either way
        return compared(ok, item.expected.removesuffix(".0"), ans)


# ---------------------------------------------------------------------------
# Web of lies (truth-teller chains)
# ---------------------------------------------------------------------------


class WebOfLies(Benchmark):
    key = "web_of_lies"
    name = "Web of lies"
    category = "reasoning"
    description = "Work out who tells the truth."
    reference = "BIG-Bench Hard 'web_of_lies' (Suzgun et al. 2022); harder variant as in LiveBench"
    default_max_tokens = 1536

    def items(self, n, seed, ctx):
        r = rng_for(self.key, seed)
        out = []
        longest = min(len(FIRST_NAMES), max(5, int(ctx.profile.get("web_max", 8))))
        for i in range(n):
            # spread from 4 people up to the profile's longest chain, so every profile has hard ones too
            length = 4 + (round(i * (longest - 4) / (n - 1)) if n > 1 else 0)
            names = r.sample(FIRST_NAMES, length)
            truth = r.random() < 0.5
            parts = [f"{names[0]} {'tells the truth' if truth else 'lies'}."]
            for a, b in zip(names[1:], names[:-1]):
                says_truth = r.random() < 0.5
                parts.append(f"{a} says {b} {'tells the truth' if says_truth else 'lies'}.")
                truth = (says_truth == truth)
            q = " ".join(parts) + f" Does {names[-1]} tell the truth?"
            out.append(Item(id=f"{seed}-{i}", messages=user(f"{q}\n{ANSWER_INSTRUCTION} (Yes or No)"),
                            expected="Yes" if truth else "No", meta={"people": length},
                            max_tokens=self.default_max_tokens))
        return out

    def grade(self, item, resp, ctx):
        ans = _answer(resp)
        return compared(_yes_no(ans) == item.expected, item.expected, ans)


# ---------------------------------------------------------------------------
# Zebra / Einstein puzzles (unique solution guaranteed by brute force)
# ---------------------------------------------------------------------------

ZEBRA_ATTRS = {
    "pet": ["cat", "dog", "parrot", "rabbit", "fish"],
    "drink": ["tea", "coffee", "milk", "juice", "water"],
    "colour": ["red", "green", "blue", "yellow", "white"],
    "job": ["doctor", "pilot", "chef", "teacher", "artist"],
}


class Zebra(Benchmark):
    key = "zebra"
    name = "Logic grid puzzles"
    category = "reasoning"
    description = "Small Einstein puzzles with exactly one solution."
    reference = "Zebra puzzles as used in LiveBench / ZebraLogic (Lin et al. 2024)"
    default_max_tokens = 3072

    def items(self, n, seed, ctx):
        r = rng_for(self.key, seed)
        out = []
        for i in range(n):
            size = 3 if i % 3 == 0 else 4  # two in three are the harder 4-house puzzles
            out.append(self._make(r, size, f"{seed}-{i}"))
        return out

    def _make(self, r, size, iid):
        attrs = ["name", *r.sample(list(ZEBRA_ATTRS), 2)]
        vals = {"name": r.sample(FIRST_NAMES, size)}
        for a in attrs[1:]:
            vals[a] = r.sample(ZEBRA_ATTRS[a], size)
        solution = {a: r.sample(vals[a], size) for a in attrs}  # solution[a][house] = value

        perms = {a: list(itertools.permutations(vals[a])) for a in attrs}
        candidates = list(itertools.product(*[perms[a] for a in attrs]))

        def pos(sol, a, v):
            return sol[attrs.index(a)].index(v)

        def desc(a, v):
            return {"name": v, "pet": f"the {v} owner", "drink": f"the {v} drinker",
                    "colour": f"the person in the {v} house", "job": f"the {v}"}[a]

        def make_clue():
            a1, a2 = r.sample(attrs, 2)
            h = r.randrange(size)
            v1 = solution[a1][h]
            kind = r.choice(["same", "same", "pos", "left", "next", "not"])
            if kind == "same":
                v2 = solution[a2][h]
                return (f"{desc(a1, v1).capitalize()} is {desc(a2, v2) if a2 != 'name' else v2}.",
                        lambda s: pos(s, a1, v1) == pos(s, a2, v2))
            if kind == "pos":
                return (f"{desc(a1, v1).capitalize()} lives in house {h + 1}.", lambda s: pos(s, a1, v1) == h)
            if kind == "not":
                hh = r.choice([x for x in range(size) if x != h])
                return (f"{desc(a1, v1).capitalize()} does not live in house {hh + 1}.",
                        lambda s: pos(s, a1, v1) != hh)
            others = [x for x in range(size) if x != h]
            h2 = r.choice(others)
            v2 = solution[a2][h2]
            if kind == "left" and h2 > h:
                return (f"{desc(a1, v1).capitalize()} lives somewhere to the left of {desc(a2, v2)}.",
                        lambda s: pos(s, a1, v1) < pos(s, a2, v2))
            if abs(h2 - h) == 1:
                return (f"{desc(a1, v1).capitalize()} lives directly next to {desc(a2, v2)}.",
                        lambda s: abs(pos(s, a1, v1) - pos(s, a2, v2)) == 1)
            return (f"{desc(a1, v1).capitalize()} does not live next to {desc(a2, v2)}.",
                    lambda s: abs(pos(s, a1, v1) - pos(s, a2, v2)) != 1)

        clues = []
        remaining = candidates
        target_attr = attrs[1]
        while len(remaining) > 1 and len(clues) < 40:
            text, fn = make_clue()
            if text in [c[0] for c in clues]:
                continue
            nxt = [s for s in remaining if fn(s)]
            if len(nxt) < len(remaining):
                clues.append((text, fn))
                remaining = nxt
        # prune redundant clues (keeps puzzles tight)
        for c in list(clues):
            rest = [x for x in clues if x is not c]
            if sum(1 for s in candidates if all(f(s) for _, f in rest)) == 1:
                clues = rest
        target_val = r.choice(vals[target_attr])
        ans_name = solution["name"][solution[target_attr].index(target_val)]
        q_text = {"pet": f"Who owns the {target_val}?", "drink": f"Who drinks {target_val}?",
                  "colour": f"Who lives in the {target_val} house?", "job": f"Who is the {target_val}?"}[target_attr]
        intro = (f"There are {size} houses in a row, numbered 1 to {size} from left to right. Each house has one "
                 f"person. The people are {', '.join(sorted(vals['name']))}. "
                 + " ".join(f"Each person has a different {a} ({', '.join(sorted(vals[a]))})." for a in attrs[1:]))
        clue_txt = "\n".join(f"{k + 1}. {c[0]}" for k, c in enumerate(clues))
        prompt = f"{intro}\n\nClues:\n{clue_txt}\n\n{q_text}\n{ANSWER_INSTRUCTION} (just the name)"
        return Item(id=iid, messages=user(prompt), expected=ans_name,
                    meta={"houses": size, "clues": len(clues)}, max_tokens=self.default_max_tokens)

    def grade(self, item, resp, ctx):
        ans = _answer(resp)
        names = [w for w in FIRST_NAMES if re.search(rf"\b{w}\b", ans)]
        return compared(names == [item.expected], item.expected, ans)


# ---------------------------------------------------------------------------
# Text operations (character-level tasks small models are bad at)
# ---------------------------------------------------------------------------

WORDS = ("strawberry banana elephant mississippi bookkeeper committee accommodate necessary occurrence "
         "parallel embarrass rhythm cappuccino possession tomorrow broccoli millennium questionnaire "
         "assessment raspberry hippopotamus tennessee balloon coffee giraffe address vacuum pepper success "
         "baggage referee mattress pineapple corridor dilemma harass silhouette threshold vanilla whisper "
         "kangaroo lighthouse marmalade notebook orchestra penguin quarantine saxophone tambourine umbrella").split()
SENT_WORDS = ("the a quick lazy brown dog fox jumps over under river city market quietly loudly green old new "
              "every morning she he they runs walks reads writes small large bright dark garden window").split()


class TextOps(Benchmark):
    key = "text_ops"
    name = "Text manipulation"
    category = "instructions"
    description = "Count letters, reverse words, sort lists."
    reference = "Procedural; the well-known 'strawberry' failure mode"
    default_max_tokens = 1024

    def items(self, n, seed, ctx):
        r = rng_for(self.key, seed)
        out = []
        for i in range(n):
            kind = i % 5
            if kind == 0:
                w = r.choice(WORDS)
                letter = r.choice(sorted(set(w)))
                q, exp = f"How many times does the letter '{letter}' appear in the word '{w}'?", str(w.count(letter))
            elif kind == 1:
                w = r.choice(WORDS)
                q, exp = f"Write the word '{w}' backwards (reversed letter by letter).", w[::-1]
            elif kind == 2:
                ws = r.sample(WORDS, r.randint(5, 8))
                q = f"Sort these words alphabetically: {', '.join(ws)}. Give them comma-separated."
                exp = ", ".join(sorted(ws))
            elif kind == 3:
                s = " ".join(r.choice(SENT_WORDS) for _ in range(r.randint(9, 18)))
                q, exp = f'How many words are in this sentence: "{s}"', str(len(s.split()))
            else:
                ws = r.sample(WORDS, 6)
                k = r.randint(2, 5)
                q = f"In the list {', '.join(ws)} - what is the {_ordinal(k)} letter of the {_ordinal(k)} word?"
                exp = ws[k - 1][k - 1]
            out.append(Item(id=f"{seed}-{i}", messages=user(f"{q}\n{ANSWER_INSTRUCTION}"), expected=exp,
                            meta={"kind": ["count", "reverse", "sort", "wordcount", "nth"][kind]},
                            max_tokens=self.default_max_tokens))
        return out

    def grade(self, item, resp, ctx):
        ans = without_brackets(_answer(resp)).strip().strip("'\"")
        kind = item.meta["kind"]
        if kind in ("count", "wordcount"):
            ok = numbers_equal(parse_number(ans), float(item.expected))
        elif kind == "sort":
            got = [w.strip().strip("'\".").lower() for w in re.split(r"[,\n]", ans) if w.strip()]
            ok = got == item.expected.split(", ")
        else:
            ok = ans.lower().replace(" ", "") == item.expected.lower()
        return compared(ok, item.expected, ans)


# ---------------------------------------------------------------------------
# JSON extraction from messy text
# ---------------------------------------------------------------------------

CITIES = ["Dublin", "Cork", "Galway", "Lisbon", "Porto", "Madrid", "Lyon", "Berlin", "Leeds", "Glasgow"]
SURNAMES = ["Murphy", "Silva", "Kowalski", "Okafor", "Tanaka", "Byrne", "Novak"]
PRODUCTS = [("USB-C hub", 39.99), ("wireless mouse", 24.5), ("standing desk", 349.0), ("monitor arm", 89.0),
            ("webcam", 64.99), ("laptop stand", 45.0), ("desk lamp", 32.75), ("keyboard", 79.9)]


def parse_json_loose(text: str):
    text = strip_thinking(text)
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise ValueError("no JSON object found")
    dec = json.JSONDecoder()
    obj, _ = dec.raw_decode(text[start:])
    return obj


def _order_fields(exp: dict, got: dict) -> list[tuple[str, object, object, bool]]:
    """(name, expected, got, whether it's right) of each field of an order."""
    ok = {k: normalize_text(str(got.get(k, ""))) == normalize_text(exp[k]) for k in ("customer_name", "order_id", "ship_to_city")}
    ok["order_date"] = str(got.get("order_date", "")).strip() == exp["order_date"]
    ok["total"] = numbers_equal(parse_number(str(got.get("total"))), exp["total"], rel=1e-4)
    ok["express"] = got.get("express") is exp["express"]
    gi = got.get("items") if isinstance(got.get("items"), list) else []
    by_name = lambda x: str(x.get("product", "")).lower() if isinstance(x, dict) else ""  # noqa: E731
    ok["items"] = len(gi) == len(exp["items"]) and all(
        isinstance(g, dict) and normalize_text(str(g.get("product", ""))) == normalize_text(e["product"])
        and parse_number(str(g.get("quantity"))) == e["quantity"]
        and numbers_equal(parse_number(str(g.get("unit_price"))), e["unit_price"], rel=1e-4)
        for g, e in zip(sorted(gi, key=by_name), sorted(exp["items"], key=by_name)))
    return [(k, exp[k], got.get(k), right) for k, right in ok.items()]


def _plainly(x) -> str:
    """A value from the JSON the way you'd write it down."""
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, (int, float)):
        return f"{x:,.2f}".removesuffix(".00")
    if isinstance(x, list):
        return ", ".join(f"{_plainly(i.get('quantity'))} x {_plainly(i.get('product'))} at {_plainly(i.get('unit_price'))}"
                         if isinstance(i, dict) else _plainly(i) for i in x) or "(nothing)"
    return "(nothing)" if x in (None, "") else str(x)


class JsonExtract(Benchmark):
    key = "json_extract"
    name = "Data extraction to JSON"
    category = "structured"
    description = "Turn a chatty customer email into exact JSON."
    reference = "Procedural; in the spirit of structured-extraction evals (e.g. StructEval, BFCL-style exact checks)"
    default_max_tokens = 1024

    def items(self, n, seed, ctx):
        r = rng_for(self.key, seed)
        out = []
        for i in range(n):
            name = f"{r.choice(FIRST_NAMES)} {r.choice(SURNAMES)}"
            oid = f"ORD-{r.randint(10000, 99999)}"
            lines = r.sample(PRODUCTS, r.randint(1, 3))
            qtys = [r.randint(1, 4) for _ in lines]
            d = dt.date(2027, 1, 1) + dt.timedelta(days=r.randint(0, 364))
            city = r.choice(CITIES)
            express = r.random() < 0.5
            total = round(sum(p * q for (_, p), q in zip(lines, qtys)), 2)
            items_txt = " and ".join(f"{q} x {p} (€{price:.2f} each)" for (p, price), q in zip(lines, qtys))
            other_city = r.choice([c for c in CITIES if c != city])
            email = (f"Hi there,\n\nHope you're well! I'm writing about my order {oid}, placed on "
                     f"{_fmt_date(d, r.randint(0, 2))}. I ordered {items_txt}. "
                     f"My sister in {other_city} recommended you, by the way. "
                     f"Could you please ship it to my office in {city}? "
                     + ("I paid for express delivery, so I'm hoping it arrives soon. " if express else
                        "Standard delivery is fine, no rush. ")
                     + f"\n\nThanks a million,\n{name}")
            schema = ('{"customer_name": string, "order_id": string, "order_date": "YYYY-MM-DD", '
                      '"items": [{"product": string, "quantity": integer, "unit_price": number}], '
                      '"total": number, "ship_to_city": string, "express": boolean}')
            prompt = (f"Extract the order details from the email below as JSON matching this schema:\n{schema}\n"
                      f"\"total\" is the sum of quantity × unit_price. Reply with only the JSON.\n\nEMAIL:\n{email}")
            exp = {"customer_name": name, "order_id": oid, "order_date": d.isoformat(),
                   "items": [{"product": p, "quantity": q, "unit_price": price} for (p, price), q in zip(lines, qtys)],
                   "total": total, "ship_to_city": city, "express": express}
            out.append(Item(id=f"{seed}-{i}", messages=user(prompt), expected=exp, max_tokens=self.default_max_tokens))
        return out

    def grade(self, item, resp, ctx):
        try:
            got = parse_json_loose(resp.content)
        except (ValueError, RecursionError) as e:
            return Grade(0.0, f"invalid JSON: {e}")
        if not isinstance(got, dict):
            return Grade(0.0, "JSON is not an object")
        fields = _order_fields(item.expected, got)
        score = sum(ok for *_, ok in fields) / len(fields)
        bad = [name for name, *_, ok in fields if not ok]
        return Grade(score, "all fields correct" if not bad else "wrong: " + ", ".join(bad),
                     json.dumps(got)[:300])

    def fields(self, item_id, prompt, response):
        if not (m := re.fullmatch(r"(\d+)-(\d{1,4})", item_id)):
            return []
        item = self.items(int(m[2]) + 1, int(m[1]), None)[-1]
        try:
            asked, got = json.loads(prompt), parse_json_loose(response)
        except (ValueError, RecursionError):
            return []
        if asked != item.messages or not isinstance(got, dict):      # asked by a version that made up other orders
            return []
        return [(name.replace("_", " "), _plainly(e), _plainly(g), ok) for name, e, g, ok in _order_fields(item.expected, got)]
