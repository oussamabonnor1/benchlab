"""Practical coding tasks, written by hand. Hidden tests are run in the sandbox."""
from __future__ import annotations

from ..core import Benchmark, Item, rng_for, strip_thinking, user
from .common import CODE_ONLY, grade_python, need_language, sample_indices

CODE_TASKS = [
    {
        "name": "parse_duration",
        "prompt": "Write a Python function `parse_duration(s: str) -> int` that converts strings like '1h30m', "
                  "'45s', '2h', '1h2m3s', '90m' into a total number of seconds. Raise ValueError for invalid input "
                  "such as '', 'abc', '5x' or '1h1h'.",
        "tests": """
assert parse_duration('1h30m') == 5400
assert parse_duration('45s') == 45
assert parse_duration('2h') == 7200
assert parse_duration('1h2m3s') == 3723
assert parse_duration('90m') == 5400
for bad in ['', 'abc', '5x', '1h1h', 'h']:
    try:
        parse_duration(bad)
        raise AssertionError('no error for ' + repr(bad))
    except ValueError:
        pass
""",
        "reference": """
import re
def parse_duration(s):
    if not s or not re.fullmatch(r'(\\d+h)?(\\d+m)?(\\d+s)?', s):
        raise ValueError(s)
    total = 0
    for num, unit in re.findall(r'(\\d+)([hms])', s):
        total += int(num) * {'h': 3600, 'm': 60, 's': 1}[unit]
    return total
""",
    },
    {
        "name": "slugify",
        "prompt": "Write `slugify(text: str) -> str`: lowercase, replace any run of non-alphanumeric characters "
                  "with a single hyphen, strip leading/trailing hyphens, and transliterate accented Latin letters "
                  "to ASCII (e.g. 'Café Déjà Vu!' -> 'cafe-deja-vu').",
        "tests": """
assert slugify('Hello, World!') == 'hello-world'
assert slugify('Café Déjà Vu!') == 'cafe-deja-vu'
assert slugify('  --Already--slugged--  ') == 'already-slugged'
assert slugify('Python 3.12 Release') == 'python-3-12-release'
assert slugify('') == ''
""",
        "reference": """
import re, unicodedata
def slugify(text):
    t = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '-', t.lower()).strip('-')
""",
    },
    {
        "name": "merge_intervals",
        "prompt": "Write `merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]` that merges "
                  "overlapping or touching closed intervals and returns them sorted. E.g. [(1,3),(2,6),(8,10),(10,12)] "
                  "-> [(1,6),(8,12)].",
        "tests": """
assert merge_intervals([(1,3),(2,6),(8,10),(10,12)]) == [(1,6),(8,12)]
assert merge_intervals([]) == []
assert merge_intervals([(5,7),(1,2)]) == [(1,2),(5,7)]
assert merge_intervals([(1,10),(2,3),(4,5)]) == [(1,10)]
assert [tuple(x) for x in merge_intervals([(3,4),(1,2)])] == [(1,2),(3,4)]
""",
        "reference": """
def merge_intervals(intervals):
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out
""",
    },
    {
        "name": "to_roman",
        "prompt": "Write `to_roman(n: int) -> str` converting an integer 1..3999 to Roman numerals "
                  "(e.g. 1994 -> 'MCMXCIV'). Raise ValueError outside that range.",
        "tests": """
assert to_roman(1) == 'I'
assert to_roman(4) == 'IV'
assert to_roman(1994) == 'MCMXCIV'
assert to_roman(3999) == 'MMMCMXCIX'
assert to_roman(2024) == 'MMXXIV'
for bad in [0, 4000, -5]:
    try:
        to_roman(bad); raise AssertionError(bad)
    except ValueError:
        pass
""",
        "reference": """
def to_roman(n):
    if not 1 <= n <= 3999: raise ValueError(n)
    vals = [(1000,'M'),(900,'CM'),(500,'D'),(400,'CD'),(100,'C'),(90,'XC'),(50,'L'),(40,'XL'),(10,'X'),(9,'IX'),(5,'V'),(4,'IV'),(1,'I')]
    s = ''
    for v, r in vals:
        while n >= v:
            s += r; n -= v
    return s
""",  # noqa: E501
    },
    {
        "name": "flatten_dict",
        "prompt": "Write `flatten_dict(d: dict, sep: str = '.') -> dict` that flattens nested dictionaries into "
                  "one level with joined keys, e.g. {'a': {'b': 1, 'c': {'d': 2}}, 'e': 3} -> "
                  "{'a.b': 1, 'a.c.d': 2, 'e': 3}. Non-dict values (including lists) are kept as-is. Empty nested "
                  "dicts disappear.",
        "tests": """
assert flatten_dict({'a': {'b': 1, 'c': {'d': 2}}, 'e': 3}) == {'a.b': 1, 'a.c.d': 2, 'e': 3}
assert flatten_dict({}) == {}
assert flatten_dict({'x': [1, {'y': 2}]}) == {'x': [1, {'y': 2}]}
assert flatten_dict({'a': {'b': 1}}, sep='/') == {'a/b': 1}
assert flatten_dict({'a': {}, 'b': 2}) == {'b': 2}
""",
        "reference": """
def flatten_dict(d, sep='.'):
    out = {}
    def go(prefix, v):
        if isinstance(v, dict):
            for k, x in v.items():
                go(f'{prefix}{sep}{k}' if prefix else str(k), x)
        else:
            out[prefix] = v
    go('', d)
    return out
""",
    },
    {
        "name": "human_bytes",
        "prompt": "Write `human_bytes(n: int) -> str` that formats a byte count using binary units with one "
                  "decimal place: 0 -> '0 B', 1023 -> '1023 B', 1024 -> '1.0 KiB', 1536 -> '1.5 KiB', "
                  "1048576 -> '1.0 MiB', up to TiB. Bytes are shown without decimals.",
        "tests": """
assert human_bytes(0) == '0 B'
assert human_bytes(1023) == '1023 B'
assert human_bytes(1024) == '1.0 KiB'
assert human_bytes(1536) == '1.5 KiB'
assert human_bytes(1048576) == '1.0 MiB'
assert human_bytes(5 * 1024**3) == '5.0 GiB'
assert human_bytes(3 * 1024**4) == '3.0 TiB'
assert human_bytes(10 * 1024**5) == '10240.0 TiB'
""",
        "reference": """
def human_bytes(n):
    if n < 1024: return f'{n} B'
    for unit in ['KiB', 'MiB', 'GiB', 'TiB']:
        n /= 1024
        if n < 1024 or unit == 'TiB':
            return f'{n:.1f} {unit}'
""",
    },
    {
        "name": "compare_versions",
        "prompt": "Write `compare_versions(a: str, b: str) -> int` for dotted version strings like '1.10.0' and "
                  "'1.9'. Return -1 if a<b, 0 if equal, 1 if a>b. Missing parts count as 0 ('1.0' == '1').",
        "tests": """
assert compare_versions('1.10.0', '1.9') == 1
assert compare_versions('1.0', '1') == 0
assert compare_versions('2.0.1', '2.0.10') == -1
assert compare_versions('0.0.0', '0') == 0
assert compare_versions('3', '2.99.99') == 1
""",
        "reference": """
def compare_versions(a, b):
    x = [int(p) for p in a.split('.')]; y = [int(p) for p in b.split('.')]
    n = max(len(x), len(y)); x += [0]*(n-len(x)); y += [0]*(n-len(y))
    return (x > y) - (x < y)
""",
    },
    {
        "name": "top_k_words",
        "prompt": "Write `top_k_words(text: str, k: int) -> list[tuple[str, int]]` returning the k most frequent "
                  "words (case-insensitive, words are runs of letters and apostrophes), as (word, count) sorted by "
                  "count descending, then alphabetically for ties.",
        "tests": """
assert top_k_words('the cat and the hat and the bat', 2) == [('the', 3), ('and', 2)]
assert top_k_words('B a b A c', 3) == [('a', 2), ('b', 2), ('c', 1)]
assert top_k_words('', 3) == []
assert top_k_words("It's it's IT'S fine.", 1) == [("it's", 3)]
""",
        "reference": """
import re
from collections import Counter
def top_k_words(text, k):
    c = Counter(re.findall(r"[a-z']+", text.lower()))
    return sorted(c.items(), key=lambda x: (-x[1], x[0]))[:k]
""",
    },
    {
        "name": "balanced",
        "prompt": "Write `balanced(s: str) -> bool` that returns True if all brackets (), [], {} in s are "
                  "balanced and properly nested. Other characters are ignored.",
        "tests": """
assert balanced('([]{()})')
assert balanced('a(b)c[d]{e}')
assert balanced('')
assert not balanced('(]')
assert not balanced('(()')
assert not balanced('())(')
assert not balanced('{[}]')
""",
        "reference": """
def balanced(s):
    st = []; pairs = {')': '(', ']': '[', '}': '{'}
    for ch in s:
        if ch in '([{': st.append(ch)
        elif ch in pairs:
            if not st or st.pop() != pairs[ch]: return False
    return not st
""",
    },
    {
        "name": "business_days",
        "prompt": "Write `business_days(start: datetime.date, end: datetime.date, holidays: set = frozenset()) -> int` "
                  "counting weekdays (Mon-Fri) from start to end inclusive, excluding dates in holidays. "
                  "Return 0 if end < start.",
        "tests": """
import datetime as dt
assert business_days(dt.date(2024,1,1), dt.date(2024,1,7)) == 5
assert business_days(dt.date(2024,1,6), dt.date(2024,1,7)) == 0
assert business_days(dt.date(2024,1,1), dt.date(2024,1,1)) == 1
assert business_days(dt.date(2024,1,1), dt.date(2024,1,31), {dt.date(2024,1,1)}) == 22
assert business_days(dt.date(2024,2,1), dt.date(2024,1,1)) == 0
""",
        "prelude": "import datetime\n",
        "reference": """
import datetime
def business_days(start, end, holidays=frozenset()):
    n = 0; d = start
    while d <= end:
        if d.weekday() < 5 and d not in holidays: n += 1
        d += datetime.timedelta(days=1)
    return n
""",
    },
    {
        "name": "rle",
        "prompt": "Write `rle_encode(s: str) -> str` and `rle_decode(s: str) -> str` for run-length encoding "
                  "where each run is written as count followed by the character, e.g. 'aaabcc' <-> '3a1b2c'. "
                  "Counts can exceed 9 (e.g. 12 x's -> '12x'). Input characters are never digits.",
        "tests": """
assert rle_encode('aaabcc') == '3a1b2c'
assert rle_encode('') == ''
assert rle_encode('x' * 12) == '12x'
assert rle_decode('3a1b2c') == 'aaabcc'
assert rle_decode('12x1y') == 'x' * 12 + 'y'
for s in ['hello world', 'zzzzzzzzzzzzzzzzzzzzzzzzzq', 'a']:
    assert rle_decode(rle_encode(s)) == s
""",
        "reference": """
import re, itertools
def rle_encode(s):
    return ''.join(f'{len(list(g))}{k}' for k, g in itertools.groupby(s))
def rle_decode(s):
    return ''.join(c * int(n) for n, c in re.findall(r'(\\d+)(\\D)', s))
""",
    },
    {
        "name": "LRUCache",
        "prompt": "Write a class `LRUCache` with `__init__(self, capacity: int)`, `get(self, key)` returning the "
                  "value or -1 if missing, and `put(self, key, value)`. When over capacity, evict the least recently "
                  "used key. Both get and put count as a use.",
        "tests": """
c = LRUCache(2)
c.put(1, 1); c.put(2, 2)
assert c.get(1) == 1
c.put(3, 3)
assert c.get(2) == -1
c.put(4, 4)
assert c.get(1) == -1
assert c.get(3) == 3 and c.get(4) == 4
c.put(3, 30)
c.put(5, 5)
assert c.get(4) == -1 and c.get(3) == 30
""",
        "reference": """
from collections import OrderedDict
class LRUCache:
    def __init__(self, capacity):
        self.c = capacity; self.d = OrderedDict()
    def get(self, key):
        if key not in self.d: return -1
        self.d.move_to_end(key); return self.d[key]
    def put(self, key, value):
        self.d[key] = value; self.d.move_to_end(key)
        if len(self.d) > self.c: self.d.popitem(last=False)
""",
    },
    {
        "name": "parse_query",
        "prompt": "Write `parse_query(qs: str) -> dict[str, list[str]]` parsing a URL query string (with or "
                  "without a leading '?') into a dict mapping each key to the list of its values in order. "
                  "Decode percent-escapes and '+' as space. Keys without '=' get an empty-string value. "
                  "E.g. '?a=1&b=x+y&a=2&flag' -> {'a': ['1', '2'], 'b': ['x y'], 'flag': ['']}.",
        "tests": """
assert parse_query('?a=1&b=x+y&a=2&flag') == {'a': ['1', '2'], 'b': ['x y'], 'flag': ['']}
assert parse_query('') == {}
assert parse_query('name=J%C3%BCrgen&city=K%C3%B6ln') == {'name': ['Jürgen'], 'city': ['Köln']}
assert parse_query('x=1&&y=2') == {'x': ['1'], 'y': ['2']}
assert parse_query('eq=a=b') == {'eq': ['a=b']}
""",
        "reference": """
from urllib.parse import unquote_plus
def parse_query(qs):
    out = {}
    for part in qs.lstrip('?').split('&'):
        if not part: continue
        k, _, v = part.partition('=')
        out.setdefault(unquote_plus(k), []).append(unquote_plus(v))
    return out
""",
    },
    {
        "name": "chunked",
        "prompt": "Write `chunked(items: list, size: int) -> list[list]` splitting a list into consecutive chunks of "
                  "the given size (last chunk may be shorter). Raise ValueError if size < 1.",
        "tests": """
assert chunked([1,2,3,4,5], 2) == [[1,2],[3,4],[5]]
assert chunked([], 3) == []
assert chunked([1,2,3], 5) == [[1,2,3]]
try:
    chunked([1], 0); raise AssertionError
except ValueError:
    pass
""",
        "reference": """
def chunked(items, size):
    if size < 1: raise ValueError(size)
    return [items[i:i+size] for i in range(0, len(items), size)]
""",
    },
    {
        "name": "group_anagrams",
        "prompt": "Write `group_anagrams(words: list[str]) -> list[list[str]]` grouping words that are anagrams of "
                  "each other (case-insensitive). Within a group keep original order; order groups by the position "
                  "of their first word in the input.",
        "tests": """
assert group_anagrams(['eat','tea','tan','ate','nat','bat']) == [['eat','tea','ate'],['tan','nat'],['bat']]
assert group_anagrams([]) == []
assert group_anagrams(['Listen','Silent','enlist','google']) == [['Listen','Silent','enlist'],['google']]
""",
        "reference": """
def group_anagrams(words):
    g = {}
    for w in words:
        g.setdefault(''.join(sorted(w.lower())), []).append(w)
    return list(g.values())
""",
    },
    {
        "name": "camel_to_snake",
        "prompt": "Write `camel_to_snake(name: str) -> str` converting camelCase / PascalCase identifiers to "
                  "snake_case, treating acronyms as one word: 'parseHTTPResponse' -> 'parse_http_response', "
                  "'UserID' -> 'user_id', 'simple' -> 'simple', 'getX' -> 'get_x'.",
        "tests": """
assert camel_to_snake('parseHTTPResponse') == 'parse_http_response'
assert camel_to_snake('UserID') == 'user_id'
assert camel_to_snake('simple') == 'simple'
assert camel_to_snake('getX') == 'get_x'
assert camel_to_snake('MyHTMLParser2') == 'my_html_parser2'
""",
        "reference": """
import re
def camel_to_snake(name):
    s = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\\1_\\2', name)
    s = re.sub(r'([a-z0-9])([A-Z])', r'\\1_\\2', s)
    return s.lower()
""",
    },
    {
        "name": "spiral",
        "prompt": "Write `spiral(matrix: list[list[int]]) -> list[int]` returning the elements of a rectangular "
                  "matrix in clockwise spiral order starting from the top-left.",
        "tests": """
assert spiral([[1,2,3],[4,5,6],[7,8,9]]) == [1,2,3,6,9,8,7,4,5]
assert spiral([[1,2,3,4],[5,6,7,8],[9,10,11,12]]) == [1,2,3,4,8,12,11,10,9,5,6,7]
assert spiral([]) == []
assert spiral([[1],[2],[3]]) == [1,2,3]
""",
        "reference": """
def spiral(m):
    out = []
    m = [row[:] for row in m]
    while m:
        out += m.pop(0)
        m = [list(r) for r in zip(*m)][::-1]
    return out
""",
    },
    {
        "name": "validate_email",
        "prompt": "Write `is_valid_email(s: str) -> bool` with these simple rules: exactly one '@'; non-empty local "
                  "part of letters, digits and . _ % + -; domain made of at least two dot-separated labels, each "
                  "1-63 letters/digits/hyphens not starting or ending with a hyphen; last label (TLD) at least 2 "
                  "letters; no consecutive dots anywhere and the local part can't start or end with a dot.",
        "tests": """
assert is_valid_email('john.doe@example.com')
assert is_valid_email('a+tag@sub.domain.ie')
assert not is_valid_email('no-at-sign.com')
assert not is_valid_email('two@@example.com')
assert not is_valid_email('.start@example.com')
assert not is_valid_email('a..b@example.com')
assert not is_valid_email('a@-bad.com')
assert not is_valid_email('a@example.c')
assert not is_valid_email('a@localhost')
assert not is_valid_email('a@exa..mple.com')
""",
        "reference": """
import re
def is_valid_email(s):
    if s.count('@') != 1: return False
    local, domain = s.split('@')
    if not re.fullmatch(r'[A-Za-z0-9._%+-]+', local) or local[0] == '.' or local[-1] == '.' or '..' in local:
        return False
    labels = domain.split('.')
    if len(labels) < 2: return False
    for l in labels:
        if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', l): return False
    return re.fullmatch(r'[A-Za-z]{2,}', labels[-1]) is not None
""",
    },
    {
        "name": "moving_average",
        "prompt": "Write `moving_average(values: list[float], window: int) -> list[float]` returning the simple "
                  "moving average for each full window, rounded to 2 decimals. Raise ValueError if window < 1. "
                  "Return [] if there are fewer values than the window.",
        "tests": """
assert moving_average([1,2,3,4,5], 2) == [1.5, 2.5, 3.5, 4.5]
assert moving_average([10, 20, 30], 3) == [20.0]
assert moving_average([1, 2], 3) == []
assert moving_average([1, 2, 2], 3) == [1.67]
try:
    moving_average([1], 0); raise AssertionError
except ValueError:
    pass
""",
        "reference": """
def moving_average(values, window):
    if window < 1: raise ValueError(window)
    return [round(sum(values[i:i+window]) / window, 2) for i in range(len(values) - window + 1)]
""",
    },
    {
        "name": "fix_bug",
        "prompt": "This function should return the second largest DISTINCT number in a list, or None if there "
                  "isn't one, but it has bugs. Write a corrected version of `second_largest`.\n\n"
                  "```python\ndef second_largest(nums):\n    nums.sort()\n    return nums[-2]\n```",
        "tests": """
assert second_largest([3, 1, 4, 4, 2]) == 3
assert second_largest([5, 5, 5]) is None
assert second_largest([]) is None
assert second_largest([7]) is None
assert second_largest([-1, -5, -3]) == -3
x = [1, 3, 2]; second_largest(x); assert x == [1, 3, 2], 'must not mutate input'
""",
        "reference": """
def second_largest(nums):
    s = sorted(set(nums))
    return s[-2] if len(s) >= 2 else None
""",
    },
]


class CodeTasks(Benchmark):
    key = "code_tasks"
    name = "Practical coding tasks"
    category = "coding"
    description = "Everyday Python helpers and bug fixes, checked by hidden tests."
    source = "curated"
    reference = "Hand-written, unpublished (contamination-free); graded by execution like HumanEval"
    default_max_tokens = 1536
    max_items = len(CODE_TASKS)

    def ensure_data(self, ctx):
        need_language("python", ctx.log)

    def items(self, n, seed, ctx):
        tasks = [CODE_TASKS[i] for i in sample_indices(len(CODE_TASKS), n, rng_for(self.key, seed))]
        return [Item(id=t["name"], messages=user(f"{t['prompt']}\n\n{CODE_ONLY}"), expected=t,
                     max_tokens=self.default_max_tokens) for t in tasks]

    def grade(self, item, resp, ctx):
        t = item.expected
        return grade_python(strip_thinking(resp.content), t["tests"], t["name"], t.get("prelude", ""))
