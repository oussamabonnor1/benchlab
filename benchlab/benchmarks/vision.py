"""Vision: questions about pictures. Only asked of models that can read them; the others get no Vision score."""
from __future__ import annotations

import re
from pathlib import Path

from ..core import ANSWER_INSTRUCTION, Item, extract_answer, parse_number, rng_for
from ..datasets_dl import read_json, read_parquet, write_json
from .common import (
    MC_FORMAT,
    DatasetBenchmark,
    MultipleChoice,
    balanced_sample,
    compared,
    final_text,
    hf,
    mc_prompt,
    sample_indices,
)

PICTURE_TOKENS = 1500      # room to leave in the context for one picture
_EXT = {b"\xff\xd8\xff": "jpg", b"\x89PN": "png"}


class _VisionBenchmark(DatasetBenchmark):
    category = "vision"
    needs_vision = True

    def fetch(self, ctx):
        """Download once, then unpack the pictures next to an index so each run doesn't re-read the big file."""
        super().fetch(ctx)
        folder = self.folder(ctx)
        parquet = folder / next(iter(self.files))
        index = folder / "index.json"
        if index.exists() and index.stat().st_mtime >= parquet.stat().st_mtime:
            return
        (folder / "images").mkdir(exist_ok=True)
        rows = []
        for i, r in enumerate(read_parquet(parquet)):
            img = r.pop("image")
            data = img["bytes"] if isinstance(img, dict) else img
            ext = _EXT.get(data[:3])
            if ext:      # a few are WebP, which the model servers can't read
                (folder / "images" / f"{i}.{ext}").write_bytes(data)
                rows.append({**self.question(r), "i": i, "file": f"{i}.{ext}"})
        write_json(index, rows)

    def load(self, folder):
        return read_json(folder / "index.json")

    def question(self, r: dict) -> dict:
        """What the index keeps of a row of the dataset."""
        raise NotImplementedError

    def picture(self, ctx, item_id: str) -> Path | None:
        i = item_id.rsplit("-", 1)[-1]
        row = next((r for r in self.rows(ctx) if str(r["i"]) == i), None)
        return self.folder(ctx) / "images" / row["file"] if row else None

    def picture_item(self, ctx, r: dict, prompt: str, meta: dict | None = None) -> Item:
        it = self.item(f"{self.key}-{r['i']}", prompt, r["answer"], meta)
        it.context_tokens += PICTURE_TOKENS
        it.images = [str(self.folder(ctx) / "images" / r["file"])]
        return it


def _split_options(q: str) -> tuple[str, list[str]] | None:
    """MMStar writes the options into the question: 'Options: A: ..., B: ...' or 'Choices:\\n(A) ...'."""
    m = re.search(r"\n(?:Options|Choices):\s*", q)
    if not m:
        return None
    head, tail = q[: m.start()], q[m.end():]
    marks, at = [], 0
    for letter in "ABCDEFGH":
        k = re.compile(rf"(?:^|[\s,.;])\(?{letter}(?:\)|:|\.)\s*").search(tail, at)
        if not k:
            break
        marks.append(k)
        at = k.end()
    if len(marks) < 2:
        return None
    ends = [m.start() for m in marks[1:]] + [len(tail)]
    opts = [tail[a.end():b].strip().rstrip(",").strip() for a, b in zip(marks, ends)]
    head = re.sub(r"^Hint:.*?\n(?=Question:)", "", head, flags=re.S)
    return re.sub(r"^Question:\s*", "", head).strip(), opts


class MMStar(MultipleChoice, _VisionBenchmark):
    key = "mmstar"
    name = "MMStar (understanding pictures)"
    description = "Questions about photos, charts and diagrams."
    reference = "Chen et al., 'Are We on the Right Way for Evaluating Large Vision-Language Models?' (NeurIPS 2024)"
    default_max_tokens = 1024
    max_items = 1500
    files = {"mmstar.parquet": (hf("Lin-Chen/MMStar", "bc98d668301da7b14f648724866e57302778ab27", "mmstar.parquet"),
                                "29afd74b0134cfab083a8909b5358577ab18fd41c1e612031577cfb3635531c2")}

    def question(self, r):
        text, options = _split_options(r["question"]) or ("", [])
        if not options or not all(options) or r["answer"] not in "ABCDEFGH"[: len(options)]:
            text, options = r["question"], []       # leave it as it is: the options are somewhere in the text
        return {"question": text, "options": options, "answer": r["answer"], "category": r["category"]}

    def items(self, n, seed, ctx):
        out = []
        for r in balanced_sample(self.rows(ctx), "category", n, rng_for(self.key, seed)):
            options = r["options"]
            prompt = (mc_prompt(r["question"] + "\n", options) if options else
                      f"{r['question']}\n\n{ANSWER_INSTRUCTION}\n{MC_FORMAT}")
            out.append(self.picture_item(ctx, r, prompt, {"options": options or list("ABCD"), "kind": r["category"]}))
        return out


_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}


class CountBench(_VisionBenchmark):
    key = "countbench"
    name = "CountBench (counting things)"
    description = "How many things are in the photo?"
    reference = ("Paiss et al., 'Teaching CLIP to Count to Ten' (ICCV 2023), question version by Beyer et al. / "
                 "moondream")
    default_max_tokens = 512
    max_items = 488
    files = {"test.parquet": (hf("vikhyatk/CountBenchQA", "76d600309e9d6147bd3713b4cd431518ac1206c8",
                                 "data/test-00000-of-00001.parquet"),
                              "a3345e936f1c78742038c906314fb440a5b8e206d66468a64d3cdb05d81190bd")}

    def question(self, r):
        return {"question": r["question"], "answer": int(r["number"])}

    def items(self, n, seed, ctx):
        rows = self.rows(ctx)
        return [self.picture_item(ctx, rows[k], f"{rows[k]['question']}\n\n{ANSWER_INSTRUCTION}\n"
                                                "The answer is a single whole number.")
                for k in sample_indices(len(rows), n, rng_for(self.key, seed))]

    def grade(self, item, resp, ctx):
        ans = extract_answer(final_text(resp))
        got = parse_number(ans)
        if got is None:
            got = next((_WORDS[w] for w in re.findall(r"[a-z]+", ans.lower()) if w in _WORDS), None)
        return compared(got is not None and got == item.expected, item.expected, ans)
