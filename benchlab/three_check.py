"""Opens one three.js page in headless Chromium, follows some steps (wait, keys, clicks) and reports what's in the scene.

Run as a separate process by threejs.try_page: JSON in on stdin, JSON out on stdout. The browser is sealed: every
request is answered from the local three.js copy or refused, and there is no route to any network, this machine included.
"""
from __future__ import annotations

import base64
import json
import re
import sys
import time
from itertools import pairwise
from pathlib import Path

from playwright.sync_api import Error, sync_playwright

from .threejs import library_file

SITE = "http://bench.invalid"
W, H = 640, 400
TICK = 0.1              # seconds of the page's time between two looks at it
START = 1767225600      # what the page's own clock says as it opens: 1 January 2026
PATIENCE = 35           # real seconds after which a page that is slow to draw isn't waited for any longer

HOOK = Path(__file__).with_name("three_hook.js").read_text()
SHIM = ("import * as T from '/three/core.js'; export * from '/three/core.js';"
        "const W = window.__lbWrap(T.WebGLRenderer); export { W as WebGLRenderer };")


def main() -> None:
    job = json.load(sys.stdin)
    errors: list[str] = []
    snaps: dict = {}
    png = None

    def answer(route):
        url = route.request.url
        path = url.removeprefix(SITE + "/").split("?")[0]
        if url.startswith(SITE + "/") and path in ("", "index.html"):
            return route.fulfill(body=job["page"], content_type="text/html; charset=utf-8")
        if url.startswith(SITE + "/three/"):
            data = SHIM.encode() if path == "three/three.js" else library_file(path[6:])
            if data is not None:
                return route.fulfill(body=data, content_type="text/javascript; charset=utf-8")
        if not path.endswith("favicon.ico") and len(errors) < 12:
            errors.append(f"tried to load {url[:120]}")
        return route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(chromium_sandbox=job["sandbox"], args=[
            "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--mute-audio",
            "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=<-loopback>",      # a dead end for anything not routed
            "--host-resolver-rules=MAP * ~NOTFOUND", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"])
        ctx = browser.new_context(viewport={"width": W, "height": H}, service_workers="block", accept_downloads=False)
        ctx.route("**/*", answer)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)[:300]) if len(errors) < 12 else None)
        page.on("dialog", lambda d: d.dismiss())
        page.add_init_script(HOOK)
        frames = lambda: page.evaluate("window.__lb ? window.__lb.frames : 0")  # noqa: E731
        # The page lives by a clock of ours, which draws 60 pictures for each of its seconds however long that takes here. So
        # a game runs the same every time, also while this computer is busy with a model.
        page.clock.install(time=START)
        page.clock.pause_at(START + 1)
        began, slow = time.time(), False

        def tick_on(do, ms: float):
            try:
                do(round(ms))
            except Error as e:                  # the page's own mistake, thrown while it drew: it goes on, as in any browser
                what = re.sub(r"^Clock\.\w+: ", "", str(e).splitlines()[0])[:300]
                if what not in errors and len(errors) < 12:
                    errors.append(what)

        def settle(secs: float, held: str = ""):
            """Let `secs` go by for the page. A key that is held repeats, as on a real keyboard."""
            nonlocal slow
            for tick in range(max(1, round(secs / TICK))):
                if time.time() - began > PATIENCE:
                    return
                if held and tick > 2:
                    page.keyboard.down(held)
                t = time.time()
                if slow:                        # 20 pictures a second have to do
                    tick_on(page.clock.fast_forward, 500 * TICK)
                    tick_on(page.clock.fast_forward, 500 * TICK)
                else:
                    tick_on(page.clock.run_for, 1000 * TICK)
                    slow = time.time() - t > 6 * TICK

        def score_rose() -> bool:
            seen = [int(m[1]) for x in snaps.values() if (m := re.search(r"score\D{0,12}(\d+)", x["text"], re.I))]
            return any(b > a for a, b in pairwise(seen))

        def tap(key: str):
            """Down for a few pictures, like a real press: many games only look at the key when they draw."""
            page.keyboard.down(key)
            settle(TICK)
            page.keyboard.up(key)

        def play(name: str, secs: float, key: str, spare: bool = False):
            """Look every half second. key: one to press now and then, "follow" to keep the paddle under the ball, or "jump"
            to jump over what comes. spare: only if the score hasn't gone up by now."""
            if spare and score_rose():
                return
            held = ""
            for tick in range(round(secs / TICK)):
                if tick % 5 == 0:
                    snaps[f"{name}{tick // 5:02}"] = page.evaluate("window.__lbSnap()")
                if key == "follow":
                    want = page.evaluate("window.__lbFollow()")
                    if held and held != want:
                        page.keyboard.up(held)
                    if want:
                        page.keyboard.down(want)
                    held = want
                elif key == "jump":
                    if page.evaluate("window.__lbJump()"):
                        tap("Space")
                elif key and tick % 10 == 9:
                    tap(key)
                settle(TICK)
            if held:
                page.keyboard.up(held)

        try:
            page.goto(SITE + "/index.html", wait_until="load", timeout=10000)
            t0 = time.time()
            while time.time() - t0 < 6 and frames() < 2:
                page.wait_for_timeout(50)       # for what it still loads
                tick_on(page.clock.run_for, 17)
            for step in job["steps"] if frames() else [("snap", "a"), ("shot",)]:   # nothing drawn: no point in playing
                do, arg = step[0], step[1:]
                if do == "wait":
                    settle(arg[0])
                elif do == "snap":
                    snaps[arg[0]] = page.evaluate("window.__lbSnap()")
                elif do == "shot":
                    png = base64.b64encode(page.screenshot(timeout=15000)).decode()
                elif do == "hold":
                    page.keyboard.down(arg[0])
                    settle(arg[1], arg[0])
                    page.keyboard.up(arg[0])
                elif do == "press":
                    tap(arg[0])
                elif do == "play":
                    play(*arg)
                elif do == "click":             # at a place on the screen, or on the box nearest to its middle
                    x, y = (page.evaluate("window.__lbMiddleBox()") or (0.5, 0.5)) if arg[0] == "box" else arg
                    page.mouse.move(x * W, y * H)
                    settle(TICK)
                    page.mouse.click(x * W, y * H)
                    settle(0.4)
                elif do == "drag":
                    page.mouse.move(W / 2, H / 2)
                    page.mouse.down()
                    for k in range(1, 9):
                        page.mouse.move(W / 2 + arg[0] * k / 8, H / 2 + arg[1] * k / 8)
                        settle(TICK)
                    page.mouse.up()
                    settle(0.2)
        except Error as e:
            errors.append("browser: " + str(e).splitlines()[0][:200])
        out = {"errors": errors, "snaps": snaps, "png": png}
        browser.close()
    json.dump(out, sys.stdout)


if __name__ == "__main__":
    main()
