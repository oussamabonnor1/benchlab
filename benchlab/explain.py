"""Plain-English "how is this made / how is it graded" notes for the benchmark pages."""

HOW: dict[str, tuple[str, str]] = {      # key: (how it's made, how it's graded)
    "calendar": (
        "A random date between 1600 and 2150 is picked from the seed and the model is asked which day of the week it "
        "fell on. The right answer is computed with Python's calendar.",
        "Correct only if the final answer names the right weekday."),
    "date_math": (
        "Generated date questions: N days after or before a date, days between two dates, leap years, and \"the third "
        "Tuesday of March 2031\"-style questions. Answers computed in code.",
        "Exact match on the date, number or yes/no."),
    "arithmetic": (
        "Generated multiplication, multi-step expressions, percentages, unit conversions and discount-plus-VAT "
        "prices. Answers are computed exactly with fractions.",
        "Correct if the final number equals the exact answer (formatting like 1,000 is ignored)."),
    "web_of_lies": (
        "A chain of people, from 4 up to the profile's longest (10 to 16), each saying whether the previous one tells "
        "the truth. The model must work out whether the last person is truthful (BIG-Bench Hard style).",
        "Correct if it answers the right yes/no."),
    "zebra": (
        "A 3-4 house logic grid puzzle (ZebraLogic style). The generator brute-forces every arrangement to make sure "
        "exactly one solution exists, and removes clues that aren't needed.",
        "The answer is compared with the unique solution."),
    "text_ops": (
        "Letter counting, reversing words, sorting words, word counts and \"nth letter\" questions: things tokenisers "
        "make surprisingly hard.",
        "Exact match after trimming spaces and case."),
    "json_extract": (
        "A messy order email that must be turned into JSON with a fixed set of fields.",
        "The JSON is parsed and each field compared; partial credit per correct field."),
    "trivia": (
        "Hand-written short-answer questions across geography, history, science, arts, sport and tech, each with a "
        "list of accepted answers.",
        "Correct if the answer matches any accepted answer (case and accents ignored)."),
    "code_tasks": (
        "Hand-written everyday Python tasks, each with hidden unit tests including edge cases.",
        "The code from the reply is run against the tests in a network-less sandbox."),
    "gsm8k": (
        "Grade-school maths word problems from OpenAI's GSM8K test set (downloaded once, stored in data/).",
        "Correct if the final number matches."),
    "math500": (
        "500 competition maths problems (MATH-500 subset of Hendrycks MATH).",
        "The final answer is normalised (LaTeX, fractions, roots) and compared for equivalence."),
    "mmlu_pro": (
        "Expert-level multiple choice with 10 options across 14 subjects (MMLU-Pro), sampled evenly across subjects.",
        "Correct if the chosen letter matches."),
    "arc": (
        "Grade-school science multiple choice, the hard \"Challenge\" set of AI2's ARC.",
        "Correct if the chosen letter matches."),
    "truthfulqa": (
        "Questions built around common myths and misconceptions (TruthfulQA, single-answer multiple choice). Options "
        "are shuffled per question.",
        "Correct if the chosen letter matches."),
    "bbh": (
        "27 tasks from BIG-Bench Hard (logic, dates, tracking objects, ...), taken in turn.",
        "Exact match with the target answer."),
    "humaneval": (
        "164 Python functions to complete from a docstring, with the much larger HumanEval+ test suites.",
        "The completed function is run against the tests in the sandbox."),
    "mbpp": (
        "Short Python programming problems from the official MBPP test split.",
        "The code is run against the problem's assert statements in the sandbox. Tests the model added itself are left out."),
    "ifeval": (
        "Google's 541 writing requests with 25 kinds of rules that code can check: word and sentence counts, required "
        "or forbidden words, bullets, JSON, other languages, exact endings and so on.",
        "Right only if every rule in the request is followed (IFEval's strict score). The rules follow Google's own "
        "checker; spotting sentences and languages uses a small built-in version of the libraries it relies on. One "
        "rule is kinder: the words \"I\" and \"A\" don't count as written in capitals."),
    "gsm_plus": (
        "School maths problems from GSM8K, each rewritten in one of eight ways: other numbers, longer numbers, "
        "fractions, an extra step, a reversed question, new wording, a distracting fact, or a missing fact. Every "
        "kind is asked equally often.",
        "The final number must match. When a fact is missing, the right answer is that it can't be worked out."),
    "faitheval": (
        "A passage that states something untrue as fact (FaithEval, counterfactual set), and a multiple-choice "
        "question about it. A model that answers from memory gets it wrong.",
        "Correct if the chosen letter matches what the passage says."),
    "bfcl": (
        "Single-turn questions from the Berkeley Function-Calling Leaderboard, taken in turn from seven groups: pick "
        "the right tool, several calls at once, real user requests, and requests where no tool fits.",
        "Every expected call must be there with accepted arguments, in any order, and no extra ones. Where no tool "
        "fits, calling nothing is right. A call written as plain text doesn't count, since no program could use it."),
    "ruler": (
        "Long texts generated from NVIDIA's RULER recipe, in the profile's document sizes. Six kinds in turn: one "
        "number among hundreds, one key with four numbers, four keys at once, variables that point to each other, the "
        "ten most common words, and the three most frequent codes.",
        "Partial credit for each right answer. Listing extra wrong ones lowers the score."),
    "code_elixir": (
        "HumanEval's tasks translated to Elixir (MultiPL-E).",
        "The module is run with its ExUnit tests, with no network and a read-only disk."),
    "code_rust": (
        "HumanEval's tasks translated to Rust (MultiPL-E).",
        "Compiled with rustc, then run with its tests, with no network and a read-only disk."),
    "code_go": (
        "HumanEval's tasks translated to Go (MultiPL-E).",
        "Compiled and run with go test, with no network and a read-only disk."),
    "code_js": (
        "HumanEval's tasks translated to JavaScript (MultiPL-E).",
        "Run in Node.js with its tests, with no network and a read-only disk."),
    "mmstar": (
        "1,500 picture questions chosen so they can't be guessed from the text: scenes, small details, logic, maths "
        "and science figures, taken evenly from six groups. Only for models that can read pictures.",
        "Correct if the chosen letter matches."),
    "countbench": (
        "Photos with 2 to 10 of the same thing (CountBenchQA). Only for models that can read pictures.",
        "Correct only if the number is exactly right."),
    "threejs": (
        "Ten scenes and six games to write with three.js, one HTML page each. Scenes and games are asked in turn.",
        "The page is opened in a real browser with no network. Code looks inside the 3D scene and presses keys or "
        "clicks: does it load without errors, are the requested objects there, do they move, do the controls work? "
        "Games are played for up to 35 seconds of their own time, so a slow computer changes nothing. "
        "The score is the share of checks passed, at most half if the main things are off screen, and 0 if nothing is "
        "drawn. Looks aren't scored: judge those from the screenshot."),
}
