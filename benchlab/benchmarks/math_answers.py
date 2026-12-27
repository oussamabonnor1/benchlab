"""Compare maths answers written in LaTeX or plain text: a small normaliser and evaluator, without sympy."""
from __future__ import annotations

import ast
import math
import operator
import re

from ..core import ANSWER_VALUE, extract_answer, numbers_equal


def _brace_arg(s: str, i: int) -> tuple[str, int]:
    """Argument starting at s[i] (skipping spaces): a {...} group or a single char. Returns (arg, end)."""
    while i < len(s) and s[i] == " ":
        i += 1
    if i >= len(s):
        return "", i
    if s[i] != "{":
        if s[i] == "\\":
            m = re.match(r"\\[a-zA-Z]+", s[i:])
            if m:
                return m.group(0), i + len(m.group(0))
        return s[i], i + 1
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
    return s[i + 1:], len(s)


def find_boxed(text: str) -> str | None:
    idx = max(text.rfind("\\boxed"), text.rfind("\\fbox"))
    if idx < 0:
        return None
    j = idx + (6 if text.startswith("\\boxed", idx) else 5)
    if j < len(text) and text[j] in "{ ":
        arg, _ = _brace_arg(text, j)
        return arg.strip()
    return None


_ANSWER_LINE_RE = re.compile(r"(?im)^[ \t*#>_]*(?:final\s+)?answer" + ANSWER_VALUE + "$")


def math_extract(text: str) -> str:
    lines = _ANSWER_LINE_RE.findall(text)
    if lines:
        cand = lines[-1]
        b = find_boxed(cand)
        return (b if b is not None else cand).strip()
    b = find_boxed(text)
    if b is not None:
        return b
    return extract_answer(text)


def _fix_fracs(s: str) -> str:
    """\\frac12 -> \\frac{1}{2}, \\frac{a}b -> \\frac{a}{b}, \\sqrt2 -> \\sqrt{2}."""
    out, i = [], 0
    while i < len(s):
        if s.startswith("\\frac", i):
            a, j = _brace_arg(s, i + 5)
            b, k = _brace_arg(s, j)
            out.append("\\frac{" + _fix_fracs(a) + "}{" + _fix_fracs(b) + "}")
            i = k
        elif s.startswith("\\sqrt", i) and not s.startswith("\\sqrt[", i):
            a, j = _brace_arg(s, i + 5)
            out.append("\\sqrt{" + _fix_fracs(a) + "}")
            i = j
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


_TEXT_CMDS = r"(?:text|textbf|textit|textrm|textnormal|mathrm|mathbf|mathit|mbox|operatorname)"


_UNICODE = str.maketrans({"−": "-", "π": "\\pi ", "∪": "\\cup ", "∈": "\\in ", "≤": "\\leq ", "≥": "\\geq ",
                          "×": "\\times ", "·": "\\cdot ", "²": "^2", "³": "^3", "±": "\\pm "})


def _mixed(m: re.Match) -> str:
    """Two and a half as one fraction, 5/2."""
    whole, top, bottom = map(int, m.groups())
    return f"\\frac{{{whole * bottom + top}}}{{{bottom}}}" if top < bottom else m[0]


def math_normalize(s: str) -> str:
    s = (s or "").strip().translate(_UNICODE)
    s = re.sub(r"√\s*\(([^()]*)\)|√\s*(\d+(?:\.\d+)?|\w)", lambda m: f"\\sqrt{{{m[1] or m[2]}}}", s).replace("√", "\\sqrt")
    s = s.replace("\n", " ").strip().strip("*").strip()
    s = s.replace("\\$", "").replace("$", "").strip().rstrip(".").strip()
    for tok in ("\\(", "\\)", "\\[", "\\]"):
        s = s.replace(tok, "")
    s = re.sub(r"\\(?:displaystyle|left|right|bigl|bigr|Bigl|Bigr|big|Big|bigg|Bigg)(?![a-zA-Z])", "", s)
    s = re.sub(r"\\[,;:!]", "", s)
    s = s.replace("\\ ", " ").replace("~", " ")
    s = re.sub(r"\\[dt]frac", r"\\frac", s)
    s = re.sub(r"\^\s*\{\s*\\circ\s*\}|\^\s*\\circ|\\circ|°|\\degree", "", s)
    s = s.replace("\\%", "").replace("%", "")
    # trailing units: "10\text{ cm}^2", "5 \mbox{ inches}"
    s = re.sub(rf"(?<=\S)\s*\\{_TEXT_CMDS}\{{\s*[a-zA-Z][a-zA-Z .]*\}}(\^\{{?\d\}}?)?\s*$", "", s)
    s = re.sub(rf"\\{_TEXT_CMDS}\{{([^{{}}]*)\}}", r"\1", s)
    s = s.replace("\\{", "{").replace("\\}", "}")
    s = s.replace("\\infty", "∞").replace("\\le ", "\\leq ").replace("\\ge ", "\\geq ")
    s = s.strip().rstrip(".").strip()
    # "x = 5", "k \in [1, 2]"  -> "5", "[1, 2]"   (only a single, simple lhs)
    if s.count("=") <= 1:
        s = re.sub(r"^[a-zA-Z](?:_\w)?\s*(?:=|\\in)\s*", "", s)
    s = re.sub(r"(?<![\d.^/])(\d+)\s+([1-9]\d*)/(\d+)(?![\d.])", _mixed, s)            # 2 1/2
    s = s.replace(" ", "")
    s = s.replace("{,}", "")
    s = _fix_fracs(s)
    s = re.sub(r"(?<![\d.^{_])(?<!\\cdot)(?<!\\times)(\d+)\\frac\{([1-9]\d*)\}\{(\d+)\}", _mixed, s)      # 2\frac{1}{2}
    s = re.sub(r"_\{(\w+)\}", r"_\1", s)
    s = re.sub(r"\^\{(\w)\}", r"^\1", s)
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    s = re.sub(r"(?<![\d\w])\.(\d)", r"0.\1", s)
    m = re.fullmatch(r"\(([A-Za-z])\)", s)
    if m:
        s = m.group(1)
    return s.strip().rstrip(".")


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow}


def _safe_eval(node):
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _safe_eval(node.operand)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        a, b = _safe_eval(node.left), _safe_eval(node.right)
        if isinstance(node.op, ast.Pow) and (abs(b) > 64 or abs(a) > 1e6):
            raise ValueError("too big")
        r = _OPS[type(node.op)](a, b)
        if isinstance(r, complex):
            raise ValueError("complex")
        return r
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt"
            and len(node.args) == 1):
        v = _safe_eval(node.args[0])
        if v < 0:
            raise ValueError("neg sqrt")
        return math.sqrt(v)
    if isinstance(node, ast.Name) and node.id == "pi":
        return math.pi
    raise ValueError("unsupported")


def _latex_to_py(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        if s.startswith("\\frac", i):
            a, j = _brace_arg(s, i + 5)
            b, k = _brace_arg(s, j)
            out.append(f"(({_latex_to_py(a)})/({_latex_to_py(b)}))")
            i = k
        elif s.startswith("\\sqrt[", i):
            close = s.index("]", i)      # ValueError if it's missing
            root = s[i + 6:close]
            a, j = _brace_arg(s, close + 1)
            out.append(f"(({_latex_to_py(a)})**(1/({_latex_to_py(root)})))")
            i = j
        elif s.startswith("\\sqrt", i):
            a, j = _brace_arg(s, i + 5)
            out.append(f"sqrt({_latex_to_py(a)})")
            i = j
        elif s.startswith("\\pi", i):
            out.append("pi")
            i += 3
        elif s.startswith("\\cdot", i):
            out.append("*")
            i += 5
        elif s.startswith("\\times", i):
            out.append("*")
            i += 6
        else:
            out.append(s[i])
            i += 1
    e = "".join(out).replace("{", "(").replace("}", ")").replace("^", "**")
    e = re.sub(r"(\d|\))\s*(?=[a-z(])", r"\1*", e)     # implicit multiplication: 2sqrt(3), 2pi, )(
    e = re.sub(r"pi\s*(?=[\d(a-z])", "pi*", e)
    return e


def latex_value(s: str) -> float | None:
    if not s or len(s) > 200:
        return None
    try:
        e = _latex_to_py(s)
        if not re.fullmatch(r"[\d.+\-*/() a-z]*", e) or set(re.findall(r"[a-z]+", e)) - {"sqrt", "pi"}:
            return None
        v = _safe_eval(ast.parse(e, mode="eval"))
        return v if math.isfinite(v) else None
    except (ValueError, SyntaxError, ArithmeticError, RecursionError, MemoryError):
        return None


def _split_top(s: str) -> tuple[str, list[str], str] | None:
    """'(1,2)' -> ('(', ['1','2'], ')'); '1,2' -> ('', ['1','2'], ''); None if not a list."""
    open_, close = "", ""
    body = s
    if len(s) >= 2 and s[0] in "([{" and s[-1] in ")]}":
        # only if the outer brackets enclose everything
        depth = 0
        for k, ch in enumerate(s):
            depth += ch in "([{"
            depth -= ch in ")]}"
            if depth == 0 and k < len(s) - 1:
                break
        else:
            open_, close, body = s[0], s[-1], s[1:-1]
    parts, depth, cur = [], 0, []
    for ch in body:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    if len(parts) < 2 and not open_:
        return None
    return open_, parts, close


def _atom_equal(a: str, b: str) -> bool:
    if a.lower() == b.lower():
        return True
    va, vb = latex_value(a), latex_value(b)
    return va is not None and vb is not None and numbers_equal(va, vb, rel=1e-6)


def _solutions(s: str) -> list[str] | None:
    """What a list or set of answers holds: "x=3,x=5" is 3 and 5, and 1 \\pm 2 is 1+2 and 1-2.
    None for a single answer, (a,b) and [a,b]."""
    brackets, parts, _ = _split_top(s) or ("", [s], "")
    parts = [re.sub(r"^[a-zA-Z]=", "", part) for part in parts]
    found = [part.replace("\\pm", sign) for part in parts for sign in ("+-" if "\\pm" in part else "+")]
    return found if brackets in ("", "{") and len(found) > 1 else None


def math_equiv(pred: str, gold: str) -> bool:
    p, g = math_normalize(pred), math_normalize(gold)
    if not p:
        return False
    if _atom_equal(p, g):
        return True
    sp, sg = _split_top(p), _split_top(g)
    if (sp and sg and len(sp[1]) == len(sg[1]) > 1 and (sp[0], sp[2]) == (sg[0], sg[2])
            and all(_atom_equal(x, y) for x, y in zip(sp[1], sg[1]))):
        return True
    if wanted := _solutions(g):         # in any order
        rest = _solutions(math_normalize(re.sub(r",?\s*(?:\\text\{\s*)?\b(?:and|or)\b\s*\}?", ",", pred))) or []
        for y in wanted:
            hit = next((x for x in rest if _atom_equal(x, y)), None)
            if hit is None:
                return False
            rest.remove(hit)
        return not rest
    # "10 inches" vs "10"
    if latex_value(g) is not None:
        m = re.fullmatch(r"(.*?\d)\s*[a-zA-Z][a-zA-Z\s.]*", pred.strip().strip("$"))
        if m and "\\" not in m.group(1):
            return _atom_equal(math_normalize(m.group(1)), g)
    return False
