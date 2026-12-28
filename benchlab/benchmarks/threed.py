"""Sixteen small three.js tasks: ten scenes and six games. Each answer is a web page, opened in a real browser.

Code checks whether it loads, draws, has the things asked for, moves, and reacts to keys and clicks. It can't judge
whether it looks good, so a screenshot is kept with every answer (and the page itself can be opened from the app).
"""
from __future__ import annotations

import colorsys
import math
import re
from collections.abc import Callable
from itertools import pairwise

from .. import threejs
from ..core import Benchmark, Grade, Item, rng_for, user
from .common import answer_text

RULES = """
Rules:
- Reply with one complete HTML page in a single ```html code block.
- Use three.js from a <script type="module"> with: import * as THREE from 'three'; An import map for 'three' and 'three/addons/' (for example 'three/addons/controls/OrbitControls.js') is already set up, so don't add your own.
- Nothing may be loaded from the internet or from files: no textures, models, fonts or sounds.
- Fill the whole window, start straight away without a menu or start button, and animate with requestAnimationFrame."""  # noqa: E501


# --------------------------------------------------------------------------- reading a scene snapshot
def rgb(o) -> tuple[float, float, float]:
    c = o["color"]
    return ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255) if c is not None else (0.5, 0.5, 0.5)


def is_colour(o, name: str) -> bool:
    if o["color"] is None:
        return False
    h, s, v = colorsys.rgb_to_hsv(*rgb(o))
    h *= 360
    if name == "white":
        return s < 0.2 and v > 0.7
    lo, hi = {"red": (345, 15), "orange": (15, 45), "yellow": (38, 66), "green": (70, 170), "brown": (10, 45)}[name]
    ok = (h >= lo or h <= hi) if lo > hi else lo <= h <= hi
    return ok and s > 0.25 and v > 0.12 and (name != "brown" or v < 0.8)


def geo(s, *kinds) -> list:
    return [o for o in s["objs"] if any(k.lower() in o["geo"].lower() for k in kinds)]


def flat(o) -> bool:
    x, y, z = o["size"]
    return min(x, z) > 2 and y < 0.35 * min(x, z)


def pairs(a, b):
    """The same object in two snapshots."""
    later = {o["id"]: o for o in b["objs"]}
    return [(o, later[o["id"]]) for o in a["objs"] if o["id"] in later]


def moved(a, b, eps=1e-3) -> float:
    return math.dist(a["pos"], b["pos"]) > eps


def turned(a, b, eps=1e-3) -> bool:
    return any(abs(x - y) > eps for i, (x, y) in enumerate(zip(a["m"], b["m"])) if i % 4 < 3 and i < 11)


def camera_moved(a, b, eps=1e-3) -> bool:
    return any(abs(x - y) > eps for x, y in zip(a.get("camera") or [], b.get("camera") or []))


def pixels_changed(a, b) -> float:
    """Share of the picture that looks different (0-1)."""
    p, q = a.get("pix") or [], b.get("pix") or []
    n = len(p) // 3
    if not n or len(q) != len(p):
        return 0.0
    return sum(max(abs(p[3 * i + k] - q[3 * i + k]) for k in range(3)) > 12 for i in range(n)) / n


def blue_below(s) -> float:
    """Share of the lower half of the picture that is blue (0-1): what a page that colours things itself really shows."""
    p = s.get("pix") or []
    low = [p[i:i + 3] for i in range(len(p) // 6 * 3, len(p), 3)]
    seen = [colorsys.rgb_to_hsv(*(x / 255 for x in c)) for c in low]
    return sum(170 <= h * 360 <= 260 and s > 0.25 and v > 0.12 for h, s, v in seen) / len(seen) if seen else 0.0


def draws(s) -> bool:
    """More than one flat colour on the page's canvas."""
    p = s.get("pix") or []
    if not p or not s.get("onpage"):
        return False
    first = p[:3]
    return sum(max(abs(p[i + k] - first[k]) for k in range(3)) > 10 for i in range(0, len(p), 3)) > 0.004 * len(p) / 3


def went(a, b, axis: int, sign: int, least=0.05) -> list:
    return [(o, q) for o, q in pairs(a, b) if sign * (q["pos"][axis] - o["pos"][axis]) > least]


def steered(s, rest0, rest1, before, after, axis, sign) -> list:
    """What moved that way while the key was held, and wasn't already doing so on its own."""
    alone = {o["id"] for o, _ in went(s[rest0], s[rest1], axis, sign, 0.02)}
    return [q for o, q in went(s[before], s[after], axis, sign, 0.08) if o["id"] not in alone]


def steps_of(s):
    """Neighbouring snapshots, first to last: for things that may only show up after a few seconds."""
    return [(s[a], s[b]) for a, b in pairwise(s)]


def in_view(objs, least=1) -> bool:
    """At least this many of them are (mostly) on the screen. A game you can't see doesn't count as working."""
    return sum(o["seen"] >= 0.4 for o in objs) >= least


def score_text(s) -> int | None:
    m = re.search(r"score\D{0,12}(\d+)", s["text"], re.I)
    return int(m.group(1)) if m else None


def score_rises(s) -> bool:
    """At any moment: a game that is lost starts again at 0, so its beginning and end say nothing."""
    scores = [x for x in map(score_text, s.values()) if x is not None]
    return any(b > a for a, b in pairwise(scores))


def lit(s) -> bool:
    return bool(s["lights"])


# --------------------------------------------------------------------------- the tasks
WATCH = [("wait", 1.0), ("snap", "a"), ("wait", 0.8), ("snap", "b"), ("shot",)]
Check = tuple[str, Callable[[dict], bool]]
TASKS: list[tuple[str, str, str, list, list[Check]]] = []


def task(key, title, text, steps, *checks):
    TASKS.append((key, title, text, steps, list(checks)))


task("cube", "Spinning cube",
     "a red cube in the middle of the screen on a dark background, lit by a light, turning continuously.",
     WATCH,
     ("has a cube", lambda s: any(max(o["size"]) < 60 for o in geo(s["a"], "Box"))),
     ("you can see it", lambda s: in_view(geo(s["a"], "Box"))),
     ("the cube is red", lambda s: any(is_colour(o, "red") for o in geo(s["a"], "Box"))),
     ("it has a light", lambda s: lit(s["a"])),
     ("it turns",
      lambda s: any(turned(a, b) for a, b in pairs(s["a"], s["b"]) if "Box" in a["geo"])
      or camera_moved(s["a"], s["b"])))


def _planets(s):
    balls = {o["id"] for o in geo(s["a"], "Sphere", "Icosa")}
    return [(a, b) for a, b in pairs(s["a"], s["b"]) if a["id"] in balls and moved(a, b, 0.01)]


def _speeds(s):
    angles = []
    for a, b in _planets(s):
        d = abs(math.atan2(b["pos"][2], b["pos"][0]) - math.atan2(a["pos"][2], a["pos"][0]))
        angles.append(round(min(d, 2 * math.pi - d), 2))
    return len(set(angles)) >= 2


task("solar", "Solar system",
     "a small solar system: a glowing yellow sun in the centre and at least three planets of different sizes and "
     "colours, each moving around the sun at its own speed.",
     WATCH,
     ("a sun and at least 3 planets", lambda s: len(geo(s["a"], "Sphere", "Icosa")) >= 4),
     ("the sun is yellow",
      lambda s: any(is_colour(o, "yellow") or is_colour(o, "orange")
                    for o in geo(s["a"], "Sphere", "Icosa") if math.hypot(*o["pos"]) < 1.5)),
     ("at least 3 planets move", lambda s: len(_planets(s)) >= 3),
     ("you can see the sun and planets", lambda s: in_view(geo(s["a"], "Sphere", "Icosa"), 4)),
     ("they move at different speeds", _speeds),
     ("different sizes", lambda s: len({round(a["size"][0], 2) for a, _ in _planets(s)}) >= 3))


def _snowballs(s):
    """The snowman's balls, from the bottom up. Other white things, such as mounds of snow around it, aren't part of it."""
    white = [o for o in geo(s["a"], "Sphere", "Icosa") if is_colour(o, "white") and max(o["size"]) > 0.2]
    big = lambda o: max(o["size"])  # noqa: E731
    stacks = []
    for base in (o for o in white if min(o["size"]) > 0.6 * big(o)):       # round, not a flat mound
        above = [o for o in white if min(o["size"]) > 0.6 * big(o)
                 and math.hypot(o["pos"][0] - base["pos"][0], o["pos"][2] - base["pos"][2]) < 0.35 * big(base)]
        stacks.append(sorted(sorted(above, key=big)[-3:], key=lambda o: o["pos"][1]))
    best = max(stacks, key=lambda t: (len(t), sum(map(big, t))), default=[])
    return best if len(best) == 3 else sorted(white, key=big)[-3:]


def _stacked(s):
    balls = _snowballs(s)
    return len(balls) == 3 and all(a["pos"][1] < b["pos"][1] and max(a["size"]) > max(b["size"]) for a, b in pairwise(balls))


task("snowman", "Snowman",
     "a snowman on snowy ground: three white balls on top of each other (biggest at the bottom), a carrot nose made "
     "from an orange cone, two dark eyes, and the camera slowly circling around it.",
     WATCH,
     ("three white balls", lambda s: len(_snowballs(s)) == 3),
     ("stacked, biggest at the bottom", _stacked),
     ("you can see it", lambda s: in_view(_snowballs(s), 3)),
     ("an orange cone nose",
      lambda s: any(is_colour(o, "orange") or is_colour(o, "red") for o in geo(s["a"], "Cone", "Cylinder"))),
     ("two dark eyes", lambda s: sum(max(rgb(o)) < 0.3 and max(o["size"]) < 1 for o in s["a"]["objs"]) >= 2),
     ("ground", lambda s: any(flat(o) for o in s["a"]["objs"])),
     ("the view circles",
      lambda s: camera_moved(s["a"], s["b"])
      or sum(moved(a, b) or turned(a, b) for a, b in pairs(s["a"], s["b"])) >= 3))


def _towers(s):
    return [o for o in geo(s["a"], "Box") if o["size"][1] > 0.5 * max(o["size"][0], o["size"][2]) and not flat(o)]


task("city", "City at night",
     "a city at night: at least 40 box-shaped buildings of different heights standing on the ground in a grid, a dark "
     "sky, some light, and the camera slowly circling the city.",
     WATCH,
     ("at least 40 buildings", lambda s: len(_towers(s)) >= 40),
     ("you can see the city", lambda s: in_view(_towers(s), 15)),
     ("different heights", lambda s: len({round(o["size"][1], 1) for o in _towers(s)}) >= 5),
     ("standing on the ground",
      lambda s: len(t := _towers(s)) >= 10
      and sum(abs(o["min"][1] - min(q["min"][1] for q in t)) < 0.6 for o in t) > 0.8 * len(t)),
     ("it has a light", lambda s: lit(s["a"])),
     ("the view circles",
      lambda s: camera_moved(s["a"], s["b"]) or sum(moved(a, b) for a, b in pairs(s["a"], s["b"])) >= 30))


def _falling(s):
    for p, q in zip(s["a"]["points"], s["b"]["points"]):
        down = sum(y2 + q["my"] < y1 + p["my"] - 1e-4 for y1, y2 in zip(p["ys"], q["ys"]))
        if (p["ys"] and down > 0.5 * len(p["ys"])) or p["uni"] != q["uni"]:
            return True
    return len(went(s["a"], s["b"], 1, -1, 1e-3)) >= 200


task("snow", "Falling snow",
     "gently falling snow: at least 500 snowflakes drifting down over a snowy ground with a few simple pine trees. "
     "Flakes that reach the ground start again at the top.",
     WATCH,
     ("at least 500 flakes", lambda s: sum(p["count"] for p in s["a"]["points"]) >= 500 or len(s["a"]["objs"]) >= 500),
     ("they fall", _falling),
     ("trees", lambda s: len([o for o in geo(s["a"], "Cone", "Cylinder") if is_colour(o, "green")]) >= 2),
     ("ground", lambda s: any(flat(o) for o in s["a"]["objs"])),
     ("still snowing later", lambda s: pixels_changed(s["a"], s["b"]) > 0.005))


def _sea(s):
    return [(a, b) for a, b in pairs(s["a"], s["b"]) if a["verts"] >= 100 and min(a["size"][0], a["size"][2]) > 2]


task("waves", "Ocean waves",
     "an ocean: one large blue water surface, seen from slightly above, whose surface really rises and falls in moving "
     "waves, under a light sky.",
     WATCH,
     ("one large, detailed surface", lambda s: bool(_sea(s))),
     ("it is blue", lambda s: any((c := rgb(a))[2] > c[0] and c[2] >= c[1] * 0.8 for a, _ in _sea(s))
      or (bool(_sea(s)) and blue_below(s["b"]) > 0.4)),
     # white waves on white water change little of the picture, a sea that lies still nothing at all
     ("the surface moves in waves",
      lambda s: any(abs(a["sum"] - b["sum"]) > 1e-4 or a["uni"] != b["uni"] for a, b in _sea(s))
      and pixels_changed(s["a"], s["b"]) > 0.003))

task("forest", "Foggy forest",
     "a foggy forest: at least 25 trees with brown trunks and green tops, at random places and in different sizes, on "
     "the ground, with real three.js fog so far trees fade away.",
     WATCH,
     ("at least 25 green tree tops",
      lambda s: len([o for o in geo(s["a"], "Cone", "Sphere", "Icosa", "Dodeca", "Cylinder")
                     if is_colour(o, "green")]) >= 25),
     ("at least 25 brown trunks",
      lambda s: len([o for o in geo(s["a"], "Cylinder", "Box") if is_colour(o, "brown")]) >= 25),
     ("different sizes",
      lambda s: len({round(o["size"][1], 1) for o in s["a"]["objs"] if is_colour(o, "green") and not flat(o)}) >= 3),
     ("ground", lambda s: any(flat(o) for o in s["a"]["objs"])),
     ("you can see the trees",
      lambda s: in_view([o for o in s["a"]["objs"] if is_colour(o, "green") and not flat(o)], 8)),
     ("fog", lambda s: s["a"]["fog"]))


def _ball(s) -> list:
    """The ball in every snapshot: of all round things, the one that moves up and down the most."""
    tracks = {}
    for snap in s.values():
        for o in geo(snap, "Sphere", "Icosa"):
            tracks.setdefault(o["id"], []).append(o)
    height = lambda t: max(o["pos"][1] for o in t) - min(o["pos"][1] for o in t)  # noqa: E731
    return max((t for t in tracks.values() if len(t) == len(s)), key=height, default=[])


def _up_and_down(s):
    d = [b["pos"][1] - a["pos"][1] for a, b in pairwise(_ball(s))]
    return any(x > 0.02 for x in d) and any(x < -0.02 for x in d)


def _above_floor(s):
    ball, floors = _ball(s), [o["max"][1] for o in s["a"]["objs"] if flat(o)]
    return bool(ball and floors) and min(o["min"][1] for o in ball) > max(floors) - 0.15 * ball[0]["size"][1]


task("ball", "Bouncing ball",
     "a ball bouncing up and down on a floor again and again, speeding up as it falls, with a real shadow on the "
     "floor. The ball must never sink into the floor.",
     [("wait", 0.8), ("snap", "a"), ("wait", 0.25), ("snap", "b"), ("wait", 0.25), ("snap", "c"), ("shot",),
      ("wait", 0.25), ("snap", "d"), ("wait", 0.25), ("snap", "e"), ("wait", 0.25), ("snap", "f"), ("wait", 0.25),
      ("snap", "g"), ("wait", 0.25), ("snap", "h")],
     ("a ball", lambda s: bool(geo(s["a"], "Sphere", "Icosa"))),
     ("a floor", lambda s: any(flat(o) for o in s["a"]["objs"])),
     ("you can see it", lambda s: in_view(geo(s["a"], "Sphere", "Icosa") + geo(s["c"], "Sphere", "Icosa"))),
     ("it goes up and down", _up_and_down),
     ("it stays above the floor",
      _above_floor),
     ("shadows are on",
      lambda s: s["a"]["shadows"] and any("Directional" in x or "Spot" in x or "Point" in x for x in s["a"]["lights"])))


def _recoloured(s, x, y):
    return [a["id"] for a, b in pairs(s[x], s[y]) if a["color"] != b["color"]]


task("click", "Click to change colour",
     "five cubes side by side in a row, centred on the screen, with the camera looking straight at the middle one. "
     "Clicking a cube changes that cube (and only that one) to a different colour. The cubes don't move.",
     [("wait", 1.0), ("snap", "a"), ("shot",), ("click", "box"), ("snap", "b"), ("click", 0.5, 0.02),
      ("snap", "c")],
     ("five cubes", lambda s: len([o for o in geo(s["a"], "Box") if not flat(o)]) == 5),
     ("in a row", lambda s: len({round(o["pos"][0], 1) for o in geo(s["a"], "Box") if not flat(o)}) >= 5),
     ("you can see all five", lambda s: in_view([o for o in geo(s["a"], "Box") if not flat(o)], 5)),
     ("clicking changes a colour", lambda s: bool(_recoloured(s, "a", "b"))),
     ("only the clicked cube", lambda s: len(_recoloured(s, "a", "b")) == 1),
     ("clicking next to them does nothing", lambda s: bool(_recoloured(s, "a", "b")) and not _recoloured(s, "b", "c")))

task("viewer", "Turn it with the mouse",
     "a shiny metallic torus knot that stands still, lit by at least two lights, which the user can look at from all "
     "sides by dragging with the mouse (use OrbitControls).",
     [("wait", 1.0), ("snap", "a"), ("shot",), ("wait", 0.4), ("snap", "b"), ("drag", 160, 40), ("snap", "c")],
     ("a torus knot", lambda s: bool(geo(s["a"], "TorusKnot"))),
     ("you can see it", lambda s: in_view(geo(s["a"], "TorusKnot"))),
     ("at least two lights", lambda s: len(s["a"]["lights"]) >= 2),
     ("still until you touch it", lambda s: bool(geo(s["a"], "TorusKnot")) and not camera_moved(s["a"], s["b"], 0.02)),
     ("dragging turns the view",
      lambda s: camera_moved(s["b"], s["c"], 0.05) or any(turned(a, b, 0.05) for a, b in pairs(s["b"], s["c"]))))

GAME = (" Show the points in the corner of the page as text, like \"Score: 0\". If the player loses, the game starts "
        "again by itself.")
LEFT_RIGHT = [("snap", "start"), ("wait", 1.0), ("snap", "a"), ("wait", 0.5), ("snap", "b"), ("shot",),
              ("hold", "ArrowRight", 0.5), ("snap", "c"), ("wait", 0.2), ("snap", "d"), ("hold", "ArrowLeft", 0.6),
              ("snap", "e"), ("wait", 1.0), ("snap", "f")]


def _obstacles(s) -> list:
    """What stands on the ground, however low or wide, apart from the box that is driven."""
    floors = [o for o in s["a"]["objs"] if flat(o)]
    if not floors:
        return []
    ground = max(floors, key=lambda o: o["size"][0] * o["size"][2])
    mine = {o["id"] for o in steered(s, "a", "b", "b", "c", 0, 1)}
    return [o for o in s["a"]["objs"] if o["id"] not in mine and not o["line"] and o["size"][1] > 0.05
            and max(o["size"][0], o["size"][2]) < 0.5 * max(ground["size"])
            and all(ground["min"][i] <= o["pos"][i] <= ground["max"][i] for i in (0, 2))]


task("drive", "Drive around",
     "a small coloured box the player drives over a large flat ground with some obstacles on it. The arrow keys move "
     "it: right goes to +x, left to -x, up to -z, down to +z. The camera follows the box from behind and above. It "
     "stands still when no key is pressed.",
     [("wait", 1.0), ("snap", "a"), ("wait", 0.4), ("snap", "b"), ("shot",), ("hold", "ArrowRight", 0.6),
      ("snap", "c"), ("hold", "ArrowUp", 0.6), ("snap", "d"), ("hold", "ArrowLeft", 0.6), ("snap", "e")],
     ("ground and obstacles", lambda s: len(_obstacles(s)) >= 2),
     ("still without a key",
      lambda s: not any(moved(a, b, 0.02) for a, b in pairs(s["a"], s["b"]) if "Box" in a["geo"])),
     ("right arrow goes right", lambda s: steered(s, "a", "b", "b", "c", 0, 1)),
     ("up arrow goes forward", lambda s: steered(s, "a", "b", "c", "d", 2, -1)),
     ("left arrow goes left", lambda s: steered(s, "a", "b", "d", "e", 0, -1)),
     ("you can see what you drive", lambda s: in_view(steered(s, "a", "b", "b", "c", 0, 1))),
     ("the camera follows", lambda s: camera_moved(s["b"], s["c"], 0.05)))

task("catch", "Catch the falling fruit",
     "a catching game: coloured balls keep falling from the top and the player slides a basket left and right along "
     "the bottom with the left and right arrow keys. Every ball caught gives a point." + GAME,
     [*LEFT_RIGHT, ("play", "p", 12.0, "follow")],
     ("balls fall",
      lambda s: any("Sphere" in o["geo"] or "Icosa" in o["geo"]
                    for a, b in steps_of(s) for o, _ in went(a, b, 1, -1, 0.03))),
     ("new balls keep coming", lambda s: len({o["id"] for k in "abcdef" for o in geo(s[k], "Sphere", "Icosa")}) >= 2),
     ("right arrow moves the basket", lambda s: steered(s, "a", "b", "b", "c", 0, 1)),
     ("left arrow moves it back", lambda s: steered(s, "a", "b", "d", "e", 0, -1)),
     ("you can see the basket", lambda s: in_view(steered(s, "a", "b", "b", "c", 0, 1))),
     ("a caught ball gives a point", score_rises),
     ("shows the score", lambda s: score_text(s["a"]) is not None))


def _paddles(s):
    """One upright box near each end of the table."""
    b = sorted((o for o in geo(s["a"], "Box", "Capsule") if not flat(o) and max(o["size"]) < 12),
               key=lambda o: o["pos"][0])
    return [b[0], b[-1]] if len(b) >= 2 and b[-1]["pos"][0] - b[0]["pos"][0] > 2 else []


def _paddle_back(s) -> bool:
    """The paddle that the up arrow moved, whichever way, goes the other way."""
    for axis in (1, 2):
        for sign in (1, -1):
            there = {o["id"] for o in steered(s, "a", "b", "b", "c", axis, sign)} & {o["id"] for o in _paddles(s)}
            if there & {o["id"] for o in steered(s, "a", "b", "c", "d", axis, -sign)}:
                return True
    return False


task("pong", "Pong",
     "3D Pong against the computer: two paddles at the left and right end of a table and a ball bouncing between them. "
     "The up and down arrow keys move the player's paddle (away from and towards the camera, or up and down); the "
     "computer moves the other." + GAME,
     [("wait", 1.0), ("snap", "a"), ("wait", 0.4), ("snap", "b"), ("shot",), ("hold", "ArrowUp", 0.5), ("snap", "c"),
      ("hold", "ArrowDown", 0.6), ("snap", "d"), ("wait", 0.5), ("snap", "e")],
     ("two paddles", lambda s: len(_paddles(s)) == 2),
     ("you can see both paddles", lambda s: in_view(_paddles(s), 2)),
     ("the ball moves",
      lambda s: any(moved(a, b, 0.05) for a, b in pairs(s["a"], s["b"])
                    if "Sphere" in a["geo"] or "Icosa" in a["geo"] or max(a["size"]) < 1.2)),
     ("up arrow moves a paddle away or up",
      lambda s: steered(s, "a", "b", "b", "c", 2, -1) or steered(s, "a", "b", "b", "c", 1, 1)),
     ("down arrow moves it back", _paddle_back),
     ("shows the score", lambda s: score_text(s["a"]) is not None or len(re.findall(r"\b\d+\b", s["a"]["text"])) >= 2))

def _bricks(s) -> list:
    """All bricks, as the page starts: some may be gone a second later."""
    paddle = {o["id"] for o in steered(s, "a", "b", "b", "c", 0, 1)}
    return [o for o in geo(s["start"], "Box") if max(o["size"]) < 12 and o["id"] not in paddle]


def _bricks_break(s) -> bool:
    """At any moment: a game that is lost puts them all back."""
    left = [len(geo(x, "Box")) for x in s.values()]
    return score_rises(s) or any(b < a for a, b in pairwise(left))


task("bricks", "Brick breaker",
     "a brick breaker game: at least 24 coloured bricks in rows at the top, a ball that bounces around and destroys "
     "the bricks it hits, and a paddle at the bottom that the player moves with the left and right arrow keys." + GAME,
     [*LEFT_RIGHT, ("play", "p", 12.0, "follow")],
     ("at least 24 bricks", lambda s: len(_bricks(s)) >= 24),
     ("you can see bricks and paddle",
      lambda s: in_view(_bricks(s), 20) and in_view(steered(s, "a", "b", "b", "c", 0, 1))),
     ("in several colours", lambda s: len({o["color"] for o in _bricks(s)}) >= 3),
     ("the ball moves",
      lambda s: any(moved(a, b, 0.05) for a, b in pairs(s["a"], s["b"])
                    if "Sphere" in a["geo"] or "Icosa" in a["geo"])),
     ("right arrow moves the paddle", lambda s: steered(s, "a", "b", "b", "c", 0, 1)),
     ("left arrow moves it back", lambda s: steered(s, "a", "b", "d", "e", 0, -1)),
     ("bricks get destroyed", _bricks_break),
     ("shows the score", lambda s: score_text(s["a"]) is not None))


def _where(s):
    """Middle of whatever is in the scene that isn't fixed: used to see which way a snake went."""
    return {tuple(round(v, 1) for v in o["pos"]) for o in s["objs"] if not flat(o)}


task("snake", "Snake",
     "the classic Snake game in 3D: a snake made of cubes moves by itself, one step at a time, over a flat square "
     "board seen from above at an angle. The arrow keys turn it, eating the red food makes it longer." + GAME,
     [("wait", 0.6), ("snap", "a"), ("wait", 0.7), ("snap", "b"), ("shot",), ("press", "ArrowUp"), ("wait", 0.8),
      ("snap", "c"), ("press", "ArrowLeft"), ("wait", 0.8), ("snap", "d")],
     ("a board", lambda s: any(flat(o) for o in s["a"]["objs"]) or len(geo(s["a"], "Box")) > 60),
     ("the snake moves by itself", lambda s: _where(s["a"]) != _where(s["b"])),
     ("red food", lambda s: any(is_colour(o, "red") for o in s["a"]["objs"])),
     ("you can see snake and food",
      lambda s: in_view([o for o in s["a"]["objs"] if is_colour(o, "red")])
      and in_view([o for o in s["a"]["objs"] if not flat(o)], 4)),
     ("the arrow keys turn it", lambda s: _turns(s)),
     ("shows the score", lambda s: score_text(s["a"]) is not None))


def _turns(s) -> bool:
    def spread(x, y, axis):
        new = _where(s[y]) - _where(s[x])
        return {p[axis] for p in new}
    # after "up" the new cubes line up along z (or y); after "left" along x
    up = max(len(spread("b", "c", 2)), len(spread("b", "c", 1)))
    left = len(spread("c", "d", 0))
    return up >= 2 and left >= 2


task("runner", "Endless runner",
     "an endless runner: the player's box stays in place while obstacles rush towards it along a road. Every obstacle "
     "comes straight at the player and hits it unless it jumps. The space bar makes it jump over them; it falls back "
     "down by gravity. The score goes up as long as the player survives." + GAME,
     [("wait", 0.6), ("snap", "a"), ("wait", 0.4), ("snap", "b"), ("shot",), ("press", "Space"), ("wait", 0.15),
      ("snap", "j1"), ("wait", 0.15), ("snap", "j2"), ("wait", 0.15), ("snap", "j3"), ("wait", 1.3), ("snap", "c"),
      ("play", "p", 20.0, "jump"), ("play", "q", 14.0, "Space", True)],
     ("a road", lambda s: any(flat(o) or max(o["size"]) > 15 for o in s["a"]["objs"])),
     ("things rush by",
      lambda s: any(math.hypot(a["pos"][0] - b["pos"][0], a["pos"][2] - b["pos"][2]) > 0.3
                    for x, y in steps_of(s) for a, b in pairs(x, y))),
     ("obstacles come straight at the player", lambda s: _in_its_way(s)),
     ("space makes it jump",
      lambda s: any(o["id"] not in {x["id"] for x, _ in went(s["a"], s["b"], 1, 1, 0.05)}
                    for j in ("j1", "j2", "j3") for o, _ in went(s["b"], s[j], 1, 1, 0.25))),
     ("you can see it jump",
      lambda s: any(in_view([q for _, q in went(s["b"], s[j], 1, 1, 0.25)]) for j in ("j1", "j2", "j3"))),
     ("it lands again", lambda s: _lands(s)),
     ("the score goes up", score_rises))


def _jumper(s, aside=math.inf) -> set:
    """What goes up after the space bar. aside: how far it may move over the ground meanwhile."""
    return {o["id"] for j in ("j1", "j2", "j3") for o, q in went(s["b"], s[j], 1, 1, 0.25)
            if math.hypot(q["pos"][0] - o["pos"][0], q["pos"][2] - o["pos"][2]) < aside}


def _in_its_way(s) -> bool:
    """Of what rushes by on the road, nearly everything would hit a player that doesn't jump. Trees and lamps beside the
    road may pass."""
    jumper = _jumper(s, 0.05)               # straight up: an obstacle kept under the road until it's needed comes up too
    me = [o for o in s["b"]["objs"] if o["id"] in jumper]
    rush = [(a, abs(b["pos"][0] - a["pos"][0]), abs(b["pos"][2] - a["pos"][2])) for x, y in steps_of(s) for a, b in pairs(x, y)
            if a["id"] not in jumper and not flat(a) and not a["line"]]
    rush = [r for r in rush if math.hypot(*r[1:]) > 0.3]
    if not me or not rush:
        return False
    side = 2 if sum(r[1] for r in rush) > sum(r[2] for r in rush) else 0         # across the road
    left, right = min(o["min"][side] for o in me), max(o["max"][side] for o in me)
    low, high = min(o["min"][1] for o in me), max(o["max"][1] for o in me)
    wide = right - left
    roads = [o for o in s["b"]["objs"] if flat(o) and o["size"][side] > 1.2 * wide
             and o["min"][side] <= (left + right) / 2 <= o["max"][side]]
    road = min(roads, key=lambda o: o["size"][side], default={"min": [left - 4 * wide] * 3, "max": [right + 4 * wide] * 3})
    coming = {o["id"]: o["min"][side] < right and o["max"][side] > left for o, *_ in rush
              if road["min"][side] < o["pos"][side] < road["max"][side] and o["min"][1] < high and o["max"][1] > low + 0.15}
    return sum(coming.values()) >= max(1, 0.8 * len(coming))


def _lands(s) -> bool:
    ground = {o["id"]: o["pos"][1] for o in s["b"]["objs"]}
    up = _jumper(s)
    return any(o["id"] in up and abs(o["pos"][1] - ground[o["id"]]) < 0.1 for o in s["c"]["objs"])


BY_KEY = {t[0]: t for t in TASKS}
# Grades saved by earlier versions know a check by its old name, or don't have it yet
RENAMED = {"up arrow moves a paddle;": "up arrow moves a paddle away or up;"}
ADDED = {"a caught ball gives a point", "obstacles come straight at the player"}
NO_ERRORS, CUT_OFF = "runs without errors", " (the answer was cut off: too long)"


def check_page(key: str, page: str) -> Grade:
    _, _, _, steps, checks = BY_KEY[key]
    files = {"html": page.encode()}
    res = threejs.try_page(page, steps)
    if res.get("png"):
        files["png"] = res["png"]
    errors = res["errors"]
    first = next(iter(res["snaps"].values()), None)
    if res.get("problem"):
        return Grade(0.0, f"0 of {len(checks) + 1} checks: {res['problem']}", files=files)
    if not first or not first["frames"] or not any(draws(x) for x in res["snaps"].values()):
        why = f"error: {errors[0]}" if errors else "nothing appears on the page"
        return Grade(0.0, f"0 of {len(checks) + 1} checks: {why}", files=files)
    failed = [f"error while running: {errors[0]}"] if errors else []
    good = 0 if errors else 1
    for label, fn in checks:
        try:
            ok = bool(fn(res["snaps"]))
        except (KeyError, IndexError, ValueError, TypeError):   # a step never happened, e.g. the page crashed half way
            ok = False
        good += ok
        if not ok:
            failed.append(label)
    n = len(checks) + 1
    score = good / n
    if any(f.startswith("you can see") for f in failed):     # it exists but it's off screen: at most half marks
        score = min(score, 0.5)
    missing = f". Missing: {'; '.join(failed)}" if failed else ": everything works"
    return Grade(score, f"{good} of {n} checks{missing}", files=files)


class ThreeJS(Benchmark):
    key = "threejs"
    name = "three.js scenes & games"
    category = "threed"
    source = "curated"
    description = "Small 3D scenes and games, opened in a real browser."
    reference = "Written for Bench Lab, in the spirit of WorldCoder-Bench and other 'code you can see' tests"
    default_max_tokens = 7000
    max_items = len(TASKS)

    def ensure_data(self, ctx):
        threejs.prepare(ctx.log)

    def items(self, n, seed, ctx):
        order = list(range(len(TASKS)))
        rng_for(self.key, seed).shuffle(order)
        # scenes and games in turn, so a short run gets both
        games = [i for i in order if GAME in TASKS[i][2] or TASKS[i][0] == "drive"]
        scenes = [i for i in order if i not in games]
        mixed = [x for pair in zip(scenes, games) for x in pair] + scenes[len(games):]
        return [Item(id=key, messages=user(f"Write a web page with three.js that shows {text}\n{RULES}"),
                     meta={"task": title}, max_tokens=self.default_max_tokens, context_tokens=9000)
                for key, title, text, _, _ in (TASKS[i] for i in mixed[:n])]

    def checks(self, item_id, detail):
        if item_id not in BY_KEY or not (m := re.search(r"(\d+) of (\d+) checks(?:\. Missing)?: ", detail)):
            return []
        rest = detail[m.end():].removesuffix(CUT_OFF)
        for old, new in RENAMED.items():
            rest = f"{rest};".replace(old, new)[:-1]
        labels = [label for label, _ in BY_KEY[item_id][4]]
        if int(m[2]) <= len(labels):
            labels = [x for x in labels if x not in ADDED]
        if rest == "everything works":
            return [(label, True) for label in (NO_ERRORS, *labels)]
        if "Missing" not in m[0]:                                # it never got as far as the checks
            return [(rest[0].upper() + rest[1:], False), *((label, False) for label in labels)]
        failed = [x for x in labels if f"; {x};" in f"; {rest};"]
        error = re.match(r"error while running: .*?(?=" + "|".join(f"; {re.escape(x)}" for x in failed) + r"|$)", rest, re.S) \
            if rest.startswith("error while running") else None
        return [(error[0], False) if error else (NO_ERRORS, True), *((label, label not in failed) for label in labels)]

    def grade(self, item, resp, ctx):
        page = threejs.page_from(answer_text(resp))
        if not page:
            return Grade(0.0, "no web page in the answer")
        g = check_page(item.id, page)
        if resp.finish_reason == "length" and g.score < 1:
            g.detail += CUT_OFF
        g.detail = f"{item.meta['task']}: {g.detail}"
        return g
