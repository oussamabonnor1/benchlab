# How Bench Lab tests and scores

## What's tested

There are three kinds of benchmark:

- **Generated**: built by plain code from a seed, with the right answer computed too. No AI writes them. They can't have leaked into
  training data, which is the idea behind GSM-Symbolic, LiveBench and DyVal. Each seed gives a new test of the same
  difficulty.
- **Hand-written**: unpublished sets written for this tool.
- **Public datasets**: standard research benchmarks, so you can compare with published numbers. Models may have seen them
  in training.

| Category | Benchmark | Kind | Based on |
|---|---|---|---|
| Reasoning | Day of the week (e.g. *15 January 1857*) | generated | Python `datetime` |
| Reasoning | Date arithmetic (N days after, days between, leap years, "3rd Tuesday of…") | generated | BIG-Bench date_understanding |
| Reasoning | Web of lies (truth-teller chains, 4-16 people) | generated | BBH / LiveBench |
| Reasoning | Logic grid puzzles (unique solution guaranteed) | generated | ZebraLogic / LiveBench |
| Reasoning | BIG-Bench Hard (27 tasks) | dataset | Suzgun et al. 2022 |
| Math | Arithmetic (multi-digit ×, order of operations, %, VAT) | generated | — |
| Math | GSM-Plus (GSM8K questions rewritten 8 ways, some unanswerable) | dataset | Li et al. 2024 |
| Math | GSM8K | dataset | Cobbe et al. 2021 |
| Math | MATH-500 (competition maths) | dataset | Hendrycks et al. 2021 / Lightman et al. 2023 |
| Knowledge | Trivia (118 short factual questions) | hand-written | TriviaQA / SimpleQA style |
| Knowledge | MMLU-Pro (14 subjects, 10 options) | dataset | Wang et al. 2024 |
| Knowledge | ARC-Challenge (science) | dataset | Clark et al. 2018 |
| Knowledge | TruthfulQA MC1 (common misconceptions) | dataset | Lin et al. 2021 |
| Instruction following | IFEval (every rule in the request must be followed) | dataset | Zhou et al. 2023 (Google) |
| Instruction following | Text manipulation (count letters, reverse, sort) | generated | the "strawberry" problem |
| Writing | FaithEval (answer from the passage, not from memory) | dataset | Ming et al. 2025 (Salesforce) |
| Structured | JSON extraction from a chatty email | generated | structured-output evals |
| Structured | BFCL v3, single turn: right tool, several calls, real requests, no tool fits | dataset | Patil et al. 2025 (Berkeley) |
| Coding | Practical Python tasks with hidden edge-case tests (20) | hand-written | executed like HumanEval |
| Coding | HumanEval+ | dataset | Chen et al. 2021 + EvalPlus (Liu et al. 2023) |
| Coding | MBPP (sanitized) | dataset | Austin et al. 2021 |
| Coding | Elixir, Rust, Go, JavaScript (HumanEval translated) | dataset | MultiPL-E (Cassano et al. 2023) |
| Long context | RULER: several facts, chains of clues, most common words, 2k-32k tokens | generated | Hsieh et al. 2024 (NVIDIA) |
| Vision | MMStar (photos, charts, diagrams) | dataset | Chen et al. 2024 |
| Vision | CountBenchQA (how many are there?) | dataset | Paiss et al. 2023 |
| 3D | 16 small three.js scenes and games | hand-written | opened in a real browser |

**Vision** is only asked of models that can read pictures. The others get no Vision score, and it isn't held against
them.

**3D** pages are opened in headless Chromium with no network. Code looks inside the scene and presses keys: does it
load, draw, contain what was asked, move and react? Games are played for up to 35 seconds. The page's clock is run by
Bench Lab, so a busy computer changes next to nothing. Looks aren't scored, so a screenshot is saved with every answer (in
`results/shots/`), and *Open the page the model made* lets you play it.

## Grading

Everything is graded **by code, never by another model**. Answers are compared exactly or numerically, rules are
checked, code is executed against tests, and JSON fields and tool arguments are compared field by field. The results are
reproducible and none of your data leaves the machine. The trade-off is that open-ended prose quality ("is this email
pleasant?") isn't scored. That's deliberate: a small local judge model is too unreliable to rank other models.

**Mistakes in the public datasets.** Some published answers are wrong. Bench Lab keeps the questions as they are and
corrects the answer only where it's plainly wrong. The questions are listed with the reason in
[corrections.py](../benchlab/benchmarks/corrections.py):

- 8 wrong answers in GSM-Plus and MMLU-Pro, such as a sum that says 296 + 17 = 213.
- 2 questions with a second option that is just as right, in MMLU-Pro and FaithEval. An option that is listed twice
  counts both times.
- 25 BIG-Bench Hard shapes that are perfect circles but have "ellipse" as the answer: both count.
- 6 questions that can't be answered as asked are left out, for example because they need a table that isn't there.
- In BFCL, "Lafayette, CA" counts for "Lafayette" when the tool itself asks for *City, State*.
- One hidden test each in HumanEval+ (a sentence that is only "I") and MBPP (the order of a pair) isn't what the question
  asks. IFEval's count of words in capitals skips "I" and "A".

So scores can differ slightly from published ones. If you find another mistake, please open an issue.

**Cut-off answers.** A model that runs out of room before it gives an answer gets no points, even if the right one was
mentioned on the way.

**Use-case scores** on the leaderboard are weighted blends of the relevant benchmarks:

- *Writing & rewriting*: IFEval + FaithEval + text manipulation
- *Quick facts*: trivia + MMLU-Pro + TruthfulQA + ARC
- *Coding helper*: half Python (practical tasks + HumanEval+ + MBPP), half Elixir, Rust, Go and JavaScript
- *Math & numbers*, *Automation (JSON & tools)*, *Reasoning, dates & logic*, *Long documents*, *Vision*, *3D*

The leaderboard's columns and the recommendations use these same nine groups. **Overall** is their plain average. A
benchmark you make yourself counts towards the group matching its category. A model you no longer care about can be
hidden from its report (*Hide from leaderboard*). Its results stay in Runs.

**Each row is one run**: every number in it comes from there. A model has one row, with its best run for the **Profile**
you pick, whatever its thinking; **Thinking** then narrows that down to one level. *Best* allows any, and *Latest* shows
the newest run instead. A run that took all of today's tests comes before one that didn't, whatever they scored, because
tests that were replaced were often easier. Runs with those are marked *older tests*.

The table shows Thinking, Overall, one column per use case, then Speed, Duration and Energy. **Columns** has more, such
as the computer it ran on. Under each model's name are its profile, its run and how many questions it was asked.

**Colours** say how good a number is. The limits are yours to change in Settings → Colours, and the *?* beside Rankings
shows them. *Duration* is compared with what is expected for the run's profile, thinking level and number of questions:
Easy 15–30 minutes, Medium 35–80, Hard 1.5–3 hours, Extreme 4–9 hours, and longer with thinking. *Energy* is what the
graphics card used, compared in the same way: up to 100 Wh is expected on Easy, 300 on Medium, 700 on Hard and 2,000 on
Extreme. It's shown as five bolts that fill up to that and turn red above it, or as the run's total in Wh, coloured by a
range for each profile.

Click a column title to see its tests, or the arrow beside it to sort by it (best first, then reversed, then back to the
normal ranking); the rank stays the same. One crown marks the best score in each column, and a star the best overall. A
column where every model scores within 5 points has a faded title, since it doesn't tell them apart at that profile.
Click a model to see the margin of error of every score. A model that skipped a test or answered clearly fewer questions
than one Easy run asks has a warning sign, and a count like *24 of 178 q*. *Quality vs speed* shows the same runs, split
into four zones: by default, good is a score of 90+ and fast is 50+ tokens/second. *Recommendations*, next to it, gives
a best pick and a backup per task.

The weights are in [report.py](../benchlab/report.py).

## Thinking

*Off*, *Low*, *Medium* and *High* are caps on the thinking tokens per question, the same for every model: 2,048 / 6,144
/ 16,384 by default, changeable in Settings. Models with levels of their own also get their closest one.
Only Unsloth Studio and Ollama can be told to turn thinking on or off. LM Studio, llama.cpp and vLLM decide that themselves:
there, the level only sets how much room a model gets, so set the thinking on the server too.

Some models think even at Off. They get the Low allowance, so they aren't cut off before answering, and the leaderboard
shows *Min* instead of *Off* for them, since that score includes thinking.

If a model uses its whole allowance without answering, Bench Lab hands back the reasoning so far and asks for the final
answer ("budget forcing", from the s1 paper). Those answers are marked *thinking budget ran out*. The same goes for a
model that works everything out in its answer and runs out of room before its final line: *room ran out*.

## Speed

Tokens per second, time to the first word, load time and time per answer are measured for every model, and saved with
the computer they were measured on. With an NVIDIA card, Bench Lab also notes memory, load and power every 2 seconds.
That covers the whole card, including anything else using it.

## Good to know

- Small profiles have few questions: trust the confidence ranges more than the last digit.
- Models may have seen the public datasets in training. The generated tests are new for every seed.
- Python answers can only use the standard library. Code that imports numpy fails.
- A question the server failed on has no score. It's shown under *Errors*, and asked again if you resume the run.
- Studio answers with whichever model is loaded, so don't switch models by hand during a run.
- GPQA isn't included: it's behind a sign-up, and small models rarely beat chance on it.
