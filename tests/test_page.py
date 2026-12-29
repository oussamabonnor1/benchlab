"""The web page in a real browser: every page opens cleanly, no name can run as code, and New run never starts an empty run."""
import json
import re
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
import uvicorn
from conftest import cannot_test
from playwright.sync_api import Error, expect, sync_playwright
from test_app import PretendModel

from benchlab import config, toolchains
from benchlab.api import settings as settings_api
from benchlab.core import duration
from benchlab.server import create_app

pytestmark = pytest.mark.browser

CODE = "<img src=x onerror=window.pwned=1>"
PAGES = {  # tab: what shows that it has loaded
    "leaderboard": "#lb-table table, #lb-empty",
    "newrun": "#nr-models table",
    "live": "#live-idle",
    "runs": "#tab-runs table, #tab-runs .empty",
    "about": '#tab-about details',
    "settings": "#lang-list table",
    "info": "#tab-info h1",
}
# Opens every tooltip on the page, then reports anything that became a real element instead of text
HOVER_ALL = """() => {
  for (const e of document.querySelectorAll("[data-tip], [data-tip-html]")) {
    e.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    if (document.querySelector('img[src="x"]')) return e.outerHTML;
  }
  return document.querySelector('img[src="x"]')?.parentElement.outerHTML || "";
}"""


class RudeModel(PretendModel):
    """A model whose name and answers are HTML. The one called "broken" only gives errors."""

    def do_GET(self):
        self.reply(json.dumps({"data": [{"id": CODE}]}).encode(), "application/json")

    def do_POST(self):
        if b'"broken"' in self.rfile.read(int(self.headers["Content-Length"])):
            self.send_error(500)
            return
        chunk = {"choices": [{"delta": {"content": f"{CODE} ANSWER: {CODE}"}}],
                 "usage": {"prompt_tokens": 9, "completion_tokens": 7}}
        self.reply(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode(), "text/event-stream")


@pytest.fixture
def app(settings, tmp_path, monkeypatch):
    """Bench Lab with a model server that has one model."""
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "benchlab.toml")
    models = ThreadingHTTPServer(("127.0.0.1", 0), RudeModel)
    threading.Thread(target=models.serve_forever, daemon=True).start()
    settings.backends[0].base_url = f"http://127.0.0.1:{models.server_port}"
    settings.hardware = {"gpu": CODE, "label": CODE}
    yield create_app(settings)
    models.shutdown()
    models.server_close()


@pytest.fixture
def address(app):
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        assert thread.is_alive(), "Bench Lab didn't start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def page(address, monkeypatch):
    if not toolchains.browser_dir():
        cannot_test("the browser isn't here yet: Bench Lab downloads it before its first 3D test")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(toolchains.browser_dir()))
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Error as e:
            cannot_test(f"the browser doesn't start: {e}")
        page = browser.new_page(base_url=address)
        page.problems = []
        page.on("console", lambda m: page.problems.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page.problems.append(str(e)))
        yield page
        browser.close()


def wait_until_idle(api):
    for _ in range(200):
        if not api.get("/api/state").json()["busy"]:
            return
        time.sleep(0.05)
    raise AssertionError("the run didn't finish")


@pytest.fixture
def results(address):
    """A finished run, in which one of two models failed, and a benchmark of your own named CODE."""
    with httpx.Client(base_url=address, headers={"X-Benchlab": "1"}) as api:
        own = {"name": CODE, "category": "knowledge", "description": CODE, "grader": "alias", "max_tokens": 64,
               "items": [{"question": CODE, "answer": [CODE]}]}
        key = api.put("/api/custom-benchmarks", json=own).raise_for_status().json()["key"]
        api.post("/api/runs", json={"backend": "local", "models": [CODE, "broken"], "profile": "light", "seed": 5,
                                    "benchmarks": ["arithmetic", key]}).raise_for_status()
        wait_until_idle(api)
        yield key
        api.delete(f"/api/custom-benchmarks/{key}")


def check(page):
    page.wait_for_load_state("networkidle")
    assert page.evaluate(HOVER_ALL) == ""
    assert page.evaluate("window.pwned") is None
    assert page.problems == []


def open_every_page(page):
    page.goto("/")
    for tab, content in PAGES.items():
        page.click(f'nav [data-tab="{tab}"]')
        page.locator(content).locator("visible=true").first.wait_for()
        check(page)


def test_first_visit(page):
    open_every_page(page)


def test_names_and_answers_stay_text(page, results):
    open_every_page(page)
    page.click('nav [data-tab="runs"]')
    page.click("tr[data-run]")
    page.click(".crumbs a")
    page.click("tr[data-run]")
    page.click("#rd-mosaic button.cell >> nth=0")
    page.click(".det-full")
    expect(page.locator(".full-graded")).to_contain_text("of 100")
    expect(page.locator(".full-two")).to_contain_text(CODE)
    check(page)
    page.keyboard.press("Escape")
    check(page)
    page.click('nav [data-tab="leaderboard"]')
    page.click("#lb-table tr.click")
    check(page)
    page.keyboard.press("Escape")
    page.click('nav [data-tab="about"]')
    page.click("text=Expand all")
    page.click(f'#tab-about [data-k="{results}"]')
    page.click(".q-top >> nth=0")
    check(page)


def test_one_question_in_full_screen(page, results):
    page.goto("/#/runs/1")
    full, about = page.locator("#full"), page.locator(".full-about")
    page.click("#rd-mosaic button.cell >> nth=0")
    page.click(".det-full")
    expect(about).to_contain_text("question 1 of")
    expect(page.get_by_role("button", name="Previous question")).to_be_disabled()
    page.mouse.wheel(0, 500)
    assert page.evaluate("scrollY") == 0                            # nothing scrolls behind it
    page.keyboard.press("ArrowRight")
    expect(about).to_contain_text("question 2 of")
    page.get_by_role("button", name="Next question").click()
    expect(about).to_contain_text("question 3 of")
    page.keyboard.press("ArrowLeft")
    expect(about).to_contain_text("question 2 of")
    page.keyboard.press("Escape")
    expect(full).to_be_hidden()
    expect(page.locator("#rd-det")).to_contain_text("question 2 of")            # the card shows where you ended
    page.locator("#rd-mosaic .mos-model").first.locator("button.cell").last.click()
    page.click(".det-full")
    expect(page.get_by_role("button", name="Next question")).to_be_disabled()
    page.keyboard.press("ArrowRight")                               # nothing after the last one
    expect(full).to_be_visible()
    page.evaluate("location.hash = '#/runs'")                       # another page closes it
    expect(full).to_be_hidden()
    assert page.problems == []


def test_full_screen_stays_on_its_question_during_a_run(page, results):
    page.goto("/")
    state = page.evaluate("fetch('/api/state').then((r) => r.json())")["state"] | {"finished": False, "phase": "running"}
    squares = page.evaluate("fetch('/api/runs/1/mosaic').then((r) => r.json())")
    model = next(m for m in squares["models"] if m["model"] == CODE)
    squares["models"] = [model]
    bench, cells = "arithmetic", model["cells"]["arithmetic"]

    def answered(n):
        model["cells"] = {bench: cells[:n]}
        squares["last"] = {"run_id": 1, "model": CODE, "bench": bench, "item_id": cells[n - 1][0]}
    answered(2)
    page.route("**/api/state", lambda r: r.fulfill(json={"busy": True, "state": {**state, "done": len(model["cells"][bench])}}))
    page.route("**/mosaic", lambda r: r.fulfill(json=squares))
    page.goto("/#/live")
    page.reload()
    page.click("#lv-det .det-full")
    expect(page.locator(".full-about")).to_contain_text("question 2 of")
    following = page.get_by_role("button", name="Next question")
    expect(following).to_be_disabled()
    answered(3)
    expect(following).to_be_enabled()                               # the next answer came in, and this one stays
    expect(page.locator(".full-about")).to_contain_text("question 2 of")
    page.keyboard.press("ArrowRight")
    expect(page.locator(".full-about")).to_contain_text("question 3 of")
    assert page.problems == []


def test_an_answer_from_the_list_opens_over_it(page, results):
    page.goto("/")
    page.click("#lb-table tr.click")
    page.click('#drawer-body [data-bench="arithmetic"]')
    page.click("#drawer-body .item >> nth=1")
    expect(page.locator(".full-about")).to_contain_text("question 2 of")
    page.keyboard.press("Escape")
    expect(page.locator("#full")).to_be_hidden()
    expect(page.locator("#drawer-body .item").first).to_be_visible()            # the list is still there
    check(page)


# language: a piece of code, and what must be coloured how
COLOURED = {
    "python": ('def f(x):\n    """a # b"""\n    return x + 1.5  # it\'s done',
               {"def": "word", '"""a # b"""': "text", "1.5": "value", "# it's done": "comment"}),
    "js": ("const a = `${b} // no`; // yes\nif (true) run('x');",
           {"const": "word", "`${b} // no`": "text", "// yes": "comment", "run": "name", "true": "value"}),
    "go": ("func main() { s := `raw \"` /* c */ }",
           {"func": "word", 'main': "name", '`raw "`': "text", "/* c */": "comment"}),
    "rust": ("fn f<'a>(s: &'a str) -> char { println!(\"hi\"); 'x' }",
             {"fn": "word", "println!": "name", '"hi"': "text", "'x'": "text"}),
    "elixir": ("def go(:ok), do: nil # end", {"def": "word", ":ok": "value", "nil": "value", "# end": "comment"}),
    "json": ('{"a": "b", "n": -2, "t": true}', {'"a"': "name", '"b"': "text", "2": "value", "true": "value"}),
    "html": ('<p class="x">5 < 6</p><script>let a = "<b>"; // c\n</script><!-- d -->',
             {"<p": "word", '"x"': "text", "let": "word", '"<b>"': "text", "// c\n": None, "<!-- d -->": "comment"}),
    "nothing": (f"def {CODE}", {}),
}


def test_code_is_coloured_and_stays_what_it_was(page):
    page.goto("/")
    for lang, (code, expected) in COLOURED.items():
        text, spans, around = page.evaluate("""async ([code, lang]) => {
            const { richText } = await import("/static/js/code.js"), box = document.createElement("div");
            const mark = "```" + lang;
            box.innerHTML = richText(`Before ${mark} inline\\n\\n${mark}\\n${code}\\n` + "```\\n  after <i>\\n");
            return [box.querySelector("code").textContent, [...box.querySelectorAll("code span")]
                .map((s) => [s.textContent, s.className.slice(2)]),
                [...box.querySelectorAll(".md-p")].map((x) => x.textContent)];
        }""", [code, lang])
        assert text == code
        assert around == [f"Before ```{lang} inline", "  after <i>"]
        for piece, kind in expected.items():
            assert kind is None or [piece, kind] in spans, (lang, piece, spans)
    assert page.evaluate("window.pwned") is None and page.problems == []


# what was written: how it's shown
SHOWN = {
    "**bold**, *slanted*, ~~gone~~ and `x*y*z`": "<b>bold</b>, <i>slanted</i>, <s>gone</s> and <code>x*y*z</code>",
    "***both*** and **a *b* c**": "<b><i>both</i></b> and <b>a <i>b</i> c</b>",
    "He has $24. One costs $4, two cost $7": "He has $24. One costs $4, two cost $7",
    "**$5** or **$6** a day, $5-$10": "<b>$5</b> or <b>$6</b> a day, $5-$10",
    "2 * 3 * 4, 2*3*4, a_b_c, __init__, **kwargs": "2 * 3 * 4, 2*3*4, a_b_c, __init__, **kwargs",
    "one\\ntwo, split('\\n') and \"\\n\", \\neq": "one\ntwo, split('\\n') and \"\\n\", \\neq",
    "a<br>b <b>c</b>": "a\nb &lt;b&gt;c&lt;/b&gt;",
    "![x](https://a.b/c.png)": "![x](https://a.b/c.png)",
    "[x](javascript:alert(1))": "[x](javascript:alert(1))",
    "[x](https://a.b/$\\alpha$)": None,
    "echo $HOME/$USER, ${a}-${b}, cash ($) or card ($)": "echo $HOME/$USER, ${a}-${b}, cash ($) or card ($)",
    "C:\\Users\\nick\\new and [^\\n]+": "C:\\Users\\nick\\new and [^\\n]+",
    "Option A:\\nThe cat [\\n1]": "Option A:\nThe cat [\n1]",
    "$\\text{\\frac12 m}$": '<span class="md-as-is">$\\text{\\frac12 m}$</span>',
    "$P \\unknown 3$": '<span class="md-as-is">$P \\unknown 3$</span>',
    "not closed: **bold and $$x": "not closed: **bold and $$x",
}


def test_a_code_block_keeps_what_is_on_its_first_line(page):
    page.goto("/")
    codes = """async (text) => { const { richText } = await import("/static/js/code.js");
        const box = document.createElement("div"); box.innerHTML = richText(text);
        return [...box.querySelectorAll("code")].map((x) => x.textContent); }"""
    for text, code in {'```json {"answer": 42}\n```': '{"answer": 42}', "```python def f(): return 1\n```": "def f(): return 1",
                       "```the answer\nis 42\n```": "the answer\nis 42", "```python\nx\n```": "x", "~~~\na\n~~~": "a",
                       "```c = 5\nprint(c)\n```": "c = 5\nprint(c)", "```python main.py\n```": "python main.py",
                       '```js title="app.js" {1,3}\nlet a\n```': "let a", "```42\n```": "42", "```python\n```": ""}.items():
        assert page.evaluate(codes, text) == [code]


def test_formulas_right_before_a_word_and_names_in_a_program(page):
    page.goto("/")
    count = """async (text) => { const { markdown } = await import("/static/js/markdown.js");
        return markdown(text).join("").split("<math").length - 1; }"""
    for text, n in {"$10$km, the $n$th, $x^2$and": 3, "a $3$x$3$ grid": 2, "$5\\,\\mathrm{\\mu g}$": 1,
                    "$PATH:$HOME and $A/$B": 0, "$5 to $6": 0}.items():
        assert page.evaluate(count, text) == n, text


def test_no_answer_can_freeze_or_break_the_page(page):
    page.goto("/")
    took = """async (text) => { const { richText } = await import("/static/js/code.js"), from = performance.now();
        return [richText(text).length, performance.now() - from]; }"""
    for text in ("# " + " " * 40_000 + "\rx",
                 "# a" + " " * 40_000 + "x", "> " * 20_000, "$a " * 15_000, "```" + "a" * 40_000 + "`",
                 "|" + " " * 40_000 + "|x\n|-" + " " * 40_000 + "x|"):
        length, ms = page.evaluate(took, text)
        assert length and ms < 1500, text[:9]


def test_markdown_looks_right_and_leaves_the_rest_alone(page):
    page.goto("/")
    draw = """async (text) => { const { markdown } = await import("/static/js/markdown.js");
        const box = document.createElement("div");
        box.innerHTML = markdown(text).join("");
        return [...box.children].map((x) => [x.className || x.localName, x.innerHTML]); }"""
    for text, html in SHOWN.items():
        [[kind, shown]] = page.evaluate(draw, text)
        assert kind == "md-p" and (shown == html if html else "<a" not in shown), text
    kinds = page.evaluate(draw, """# Title
3. three
7. seven
   more
  - below

> said

---
| a | b |
|---|:-:|
| 1 | 2 |
End""")
    assert [k for k, _ in kinds] == ["md-h big", "md-li", "md-li", "md-li", "blockquote", "hr", "md-table", "md-p"]
    assert "3." in kinds[1][1] and "7." in kinds[2][1]              # they keep the numbers they were given
    assert "seven\nmore" in kinds[2][1] and kinds[6][1].count("<td>") == 2
    assert page.evaluate(draw, f"{CODE} **{CODE}** `{CODE}` $${CODE}$$ [{CODE}](https://a.b)")
    assert page.evaluate("window.pwned") is None and page.problems == []


def test_formulas(page):
    page.goto("/")
    read = """async (text) => { const { formula } = await import("/static/js/formula.js");
        const html = formula(text);
        if (html == null) return null; const box = document.createElement("div"); box.innerHTML = html;
        return [box.textContent.replace(/\\s+/g, ""), [...box.querySelectorAll("*")].map((x) => x.localName)]; }"""
    for text, said, tags in ((r"\frac{3}{4} \ne \frac12", "34≠12", {"mfrac"}),
                             (r"x_1^2 + \sqrt[3]{8}", "x12+83", {"msubsup", "mroot"}),
                             (r"\sum_{i=1}^{n} a_i \le 5", "∑i=1nai≤5", {"munderover", "msub"}),
                             (r"1{,}000 \text{ km}", "1,000km", {"mtext"}),
                             (r"\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}", "(1234)", {"mtable", "mtd"}),
                             (r"\left( \frac{a}{b} \right)^2", "(ab)2", {"msup"}), (r"a &= b", None, set()),
                             (r"\frac{1}", None, set()),
                             (r"\text{" + CODE + "}", CODE.replace(" ", ""), {"mtext"}),
                             ("{" * 500, None, set()), ("x^2^3", None, set())):
        got = page.evaluate(read, text)
        assert (got and got[0]) == said, text
        assert tags <= set(got[1] if got else []), text
    assert page.evaluate("window.pwned") is None and page.problems == []


def test_an_answer_can_be_seen_as_it_was_written(page, results):
    page.goto("/#/runs/1")
    page.route("**/api/result?*", lambda r: r.fulfill(json={**r.fetch().json(), "response": "**5** is $x^2$"}))
    page.click("#rd-mosaic button.cell >> nth=0")
    page.click(".det-full")
    answer, switch = page.locator(".full-two section").nth(1), page.get_by_role("button", name="As written")
    expect(answer.locator("b")).to_have_text("5")
    expect(answer.locator("msup")).to_have_count(1)
    switch.click()
    expect(answer).to_contain_text("**5** is $x^2$")
    page.keyboard.press("ArrowRight")                               # it stays that way for the next question
    expect(page.locator(".full-about")).to_contain_text("question 2 of")
    expect(switch).to_have_attribute("aria-pressed", "true")
    switch.click()
    expect(answer.locator("b")).to_have_text("5")
    assert page.problems == []


def test_a_growing_answer_keeps_what_you_selected(page):
    page.goto("/")
    kept = page.evaluate("""async () => {
        const { fillText } = await import("/static/js/code.js");
        const box = document.createElement("div"), said = [];
        document.body.append(box);
        const text = "Here it is:\\n```python\\ndef f():\\n    return 1\\n```\\nDone, and more";
        for (let i = 0; i <= text.length; i++) {
            fillText(box, text.slice(0, i));
            if (i === 20) getSelection().selectAllChildren(box.firstChild);
        }
        said.push(getSelection().toString(), box.children.length,
            box.querySelector("code").textContent, box.lastChild.textContent);
        fillText(box, "Next");
        return [...said, box.textContent];
    }""")
    assert kept == ["Here it is:", 3, "def f():\n    return 1", "Done, and more", "Next"]


def test_code_can_be_copied(page, results):
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto("/")
    page.evaluate("""async () => { const { richText } = await import("/static/js/code.js");
        document.querySelector("main").insertAdjacentHTML("afterbegin", richText("```python\\nx = 1 < 2\\n```")); }""")
    page.hover(".code-box")
    page.click(".code-copy")
    expect(page.locator(".code-copy")).to_have_text("Copied")
    assert page.evaluate("navigator.clipboard.readText()") == "x = 1 < 2"


def new_run(page):
    page.goto("/")
    page.click('nav [data-tab="newrun"]')
    page.locator("#nr-models table").wait_for()


def test_start_needs_a_question(page):
    new_run(page)
    page.check("#nr-models tbody input")
    expect(page.locator("#nr-start")).to_be_enabled()
    page.click("text=Benchmark questions")
    ticked = page.locator("#drawer .bench-item input:checked")
    while ticked.count():
        ticked.first.uncheck()
    expect(page.locator("#nr-start")).to_be_enabled()               # not before Save
    page.click("#nq-save")
    expect(page.locator("#nr-edited")).to_be_visible()
    expect(page.locator("#nr-plan")).to_contain_text("0 benchmarks")
    expect(page.locator("#nr-start")).to_be_disabled()


def test_start_waits_for_the_server(page):
    down = {"ok": False, "error": "local is offline.", "models": []}
    new_run(page)
    page.check("#nr-models tbody input")
    start, note = page.locator("#nr-start"), page.locator("#nr-offline")
    expect(start).to_be_enabled()
    expect(note).to_be_hidden()
    page.route("**/api/backends/*/*", lambda route: route.fulfill(json=down))       # it stops, with the page open
    expect(start).to_be_disabled(timeout=8000)
    expect(note).to_contain_text("local is offline.")
    page.uncheck("#nr-models tbody input")
    page.check("#nr-models tbody input")
    expect(start).to_be_disabled()
    page.unroute("**/api/backends/*/*")
    expect(start).to_be_enabled(timeout=8000)                                       # and it's back
    expect(note).to_be_hidden()
    assert not page.problems


def test_adding_a_server_ends_when_it_connects(page, app):
    page.goto("/#/settings")
    page.click("#srv-add")
    save = page.locator("#sv-save")
    page.fill("#sv-name", "LM Studio")
    page.fill("#sv-url", "http://127.0.0.1:9")
    save.click()
    expect(page.locator("#sv-result")).to_contain_text("Saved, but not connected: LM-Studio is offline.", timeout=20000)
    expect(save).to_have_text("Try again")                  # it stays, to put it right
    expect(page.locator("#sv-cancel")).to_have_text("Close")
    page.fill("#sv-url", app.state.shared.settings.backends[0].base_url)
    save.click()
    expect(page.locator("dialog[open]")).to_have_count(0)                           # nothing left to do, so it closes
    expect(page.locator("#toast")).to_have_text("LM-Studio is connected · 1 model")
    expect(page.locator("#srv-list")).to_contain_text("LM-Studio")
    assert [b.name for b in app.state.shared.settings.backends] == ["local", "LM-Studio"]
    assert page.problems == []


def test_new_run_asks_for_a_missing_key(page):
    page.goto("/")
    api, saved, what = "**/api/backends/local", [], "missing"
    trouble = lambda: {"ok": False, "error": "local needs an API key.", "key": what, "models": []}  # noqa: E731
    page.route(f"{api}/*", lambda route: route.fulfill(json=trouble()))
    page.route(api, lambda route: (saved.append(route.request.post_data_json), route.fulfill(json={"ok": True})))
    page.click('nav [data-tab="newrun"]')
    box, start = page.locator(".key-ask"), page.locator("#nr-start")
    expect(box).to_contain_text("local needs an API key")
    expect(box.locator(".mlogo")).to_be_visible()
    expect(page.locator("#nr-offline")).to_be_hidden()                # said once
    expect(start).to_be_disabled()
    what = "refused"
    page.get_by_label("API key").fill("wrong")
    page.keyboard.press("Enter")
    expect(box).to_contain_text("local refused this API key")
    page.unroute(f"{api}/*")
    page.get_by_label("API key").fill("right")
    box.get_by_role("button", name="Save").click()
    expect(page.locator("#nr-models .model-row")).to_have_count(1)
    expect(box).to_have_count(0)
    assert saved == [{"api_key": "wrong"}, {"api_key": "right"}]
    page.check("#nr-models tbody input")
    expect(start).to_be_enabled()
    assert page.problems == []


def test_rerun_drops_models_that_are_gone(page, results):
    gone = {"ok": True, "models": [{"id": "other"}, {"id": CODE, "extra": {"partial": True}}]}
    page.route("**/api/backends/*/status*", lambda route: route.fulfill(json=gone))
    page.goto("/")
    page.click('nav [data-tab="runs"]')
    page.get_by_role("button", name="Edit and rerun").click()
    expect(page.locator("#nr-models")).to_contain_text("incomplete")
    expect(page.locator("#nr-models tbody input:checked")).to_have_count(0)
    expect(page.locator("#nr-plan")).to_contain_text("No models")
    expect(page.locator("#nr-start")).to_be_disabled()


def test_benchmark_groups_start_closed(page, results):
    page.goto("/#/benchmarks")
    groups, opened = page.locator("#about-list details"), page.locator("#about-list details[open]")
    expect(page.get_by_text("GSM8K (grade-school math)")).to_be_hidden()
    page.get_by_role("heading", name="Math").click()
    expect(page.get_by_text("GSM8K (grade-school math)")).to_be_visible()
    page.click("text=Expand all")
    expect(opened).to_have_count(groups.count())
    page.click("text=Collapse all")
    expect(opened).to_have_count(0)
    assert page.problems == []


def test_settings_marks_the_section_you_are_in(page, results):
    page.goto("/#/settings")
    here = page.locator("#set-nav a.on")
    expect(here).to_have_text("Servers")
    page.click("#set-nav >> text=Thinking")
    expect(here).to_have_text("Thinking")
    page.click("#set-nav [data-jump=set-look]")
    expect(here).to_have_text("Appearance")
    page.click("#set-nav [data-jump=set-files]")
    expect(here).to_have_text("Files")
    expect(page.locator("#set-paths .fc-copy")).to_have_count(5)
    expect(page.locator("#prof-list .pmark")).to_have_count(4)
    assert page.problems == []


def test_new_run_is_one_block_with_the_summary_across(page, address):
    page.goto("/#/new-run")
    expect(page.locator("#nr-models td").first).to_be_visible()
    side, questions, bar = (page.locator(s).bounding_box() for s in (".nr-side", ".nr-questions", ".nr-bar"))
    assert abs(side["y"] + side["height"] - questions["y"] - questions["height"]) < 1       # they end on the same line
    assert (bar["x"], bar["x"] + bar["width"]) == (side["x"], questions["x"] + questions["width"])


def test_profiles_have_one_more_bar_each(page, address):
    page.goto("/#/new-run")
    expect(page.locator("#nr-profiles .pmark")).to_have_count(4)
    lit = "(all) => all.map((e) => e.querySelectorAll('.on').length)"
    assert page.locator("#nr-profiles .pmark").evaluate_all(lit) == [1, 2, 3, 4]
    places = page.locator("#nr-profiles .pmark").evaluate_all("(all) => all.map((e) => e.getBoundingClientRect().x)")
    assert len(set(places)) == 1                                    # under each other, however long the names
    page.goto("/#/about")
    expect(page.locator("#info-prof .pmark")).to_have_count(4)


def test_benchmarks_say_how_many_questions_they_have(page, address):
    page.goto("/#/benchmarks")
    page.click("#bm-all")
    group = page.locator(".bm-group", has_text="MMLU-Pro")
    expect(group.locator(".bm-row", has_text="MMLU-Pro")).to_contain_text("12,027 questions")
    expect(group.locator("summary")).to_contain_text("14,107 questions")
    expect(page.locator(".bm-row", has_text="Day of the week")).to_contain_text("Unlimited")


def test_one_small_set_of_text_styles():
    """Six sizes and two weights, listed at the top of style.css. Column titles may shrink to fit their column."""
    css = (Path(__file__).parent.parent / "benchlab/static/style.css").read_text()
    sizes = {s for s in re.findall(r"font-size: ([^;}]+)", css) if not s.startswith("clamp(")}
    assert sizes - {"inherit"} == {f"var(--text-{s})" for s in ("xs", "s", "m", "l", "xl", "xxl")}
    assert set(re.findall(r"font-weight: ([^;}]+)", css)) == {"400", "700"}


def test_your_own_table_colours(page, results):
    page.emulate_media(color_scheme="dark")
    page.goto("/#/settings")
    red, reset = page.locator("#lim-form [data-heat=red]"), page.locator("#heat-reset")
    usual = red.input_value()
    expect(reset).to_be_hidden()
    below = page.locator("#lim-form span.heat-red").first
    look = "(e) => [getComputedStyle(e).backgroundColor, getComputedStyle(e).color]"
    red.fill("#ffccd0")
    assert below.evaluate(look) == ["rgb(255, 204, 208)", "rgb(17, 17, 17)"]        # dark text on a light colour
    page.reload()
    expect(red).to_have_value("#ffccd0")
    page.emulate_media(color_scheme="light")                                        # each theme has its own
    expect(red).not_to_have_value("#ffccd0")
    expect(reset).to_be_hidden()
    page.emulate_media(color_scheme="dark")
    reset.click()
    expect(red).to_have_value(usual)
    red.fill("#ffccd0")
    page.click("#lim-reset")                                                       # everything on the card, colours too
    expect(red).to_have_value(usual)
    sizes = page.locator("#lim-form .lim[class*=heat-]").evaluate_all("(all) => all.map((e) => e.offsetHeight).filter(Boolean)")
    assert len(set(sizes)) == 1
    assert page.problems == []


def test_two_runs_compared(page, results):
    page.goto("/")
    report = page.evaluate("fetch('/api/runs/1/report').then((r) => r.json())")
    later = {"run": {**report["run"], "id": 2}, "models": [{**m, "speed": {**m["speed"]}} for m in report["models"]]}
    before, after = report["models"][0], later["models"][0]
    before["speed"] |= {"tokens_per_sec": 40, "items": 100, "time_taken": 100, "wrong": 10}
    after["speed"] |= {"tokens_per_sec": 20, "items": 200, "time_taken": 200, "wrong": 80}
    page.route("**/api/runs/1/report", lambda r: r.fulfill(json=report))
    page.route("**/api/runs/2/report", lambda r: r.fulfill(json=later))
    page.goto("/#/runs/1-2")
    rows = page.locator(".cmp-table").nth(1).locator("tbody").first.locator("tr")
    one, two = rows.filter(has_text="#1 ·"), rows.filter(has_text="#2 ·")
    badges = lambda row, kind: row.locator(f".move.{kind}").all_text_contents()  # noqa: E731
    expect(one).to_contain_text("40 tok/s")
    expect(two).to_contain_text("20 tok/s")
    assert badges(one, "good") == ["▼ 30%", "▲ 100%"] and badges(one, "bad") == []       # wrong: 10% of 100, then 40% of 200
    assert badges(two, "bad") == ["▲ 30%", "▼ 50%"] and badges(two, "good") == []
    assert badges(one, "sure") == badges(one, "good") and badges(two, "sure") == badges(two, "bad")
    for row in (one, two):
        expect(row).to_contain_text("1.0s each")                                # twice the time for twice the questions
    assert page.problems == []


def test_two_different_models_compared(page, results):
    page.goto("/")
    report = page.evaluate("fetch('/api/runs/1/report').then((r) => r.json())")
    model = next(m for m in report["models"] if m["speed"]["items"])
    use = next(iter(model["use_cases"]))
    q8, qat, small = ({**model, "model": name, "overall": score, "speed": {**model["speed"], "tokens_per_sec": tps},
                       "use_cases": {use: {**model["use_cases"][use], "score": score}}}
                      for name, score, tps in (("a/Q8", .8, 20), ("a/QAT", .9, 40), ("a/Small", .5, 80)))
    runs = {1: [q8], 2: [qat]}

    def answer(route):
        n = int(route.request.url.split("/")[-2])
        route.fulfill(json={"run": {**report["run"], "id": n}, "models": runs[n]})

    page.route("**/api/runs/*/report", answer)
    page.goto("/#/runs/1-2")
    used, tables = page.locator(".cmp-grid .card").nth(1), page.locator(".cmp-table")
    for text in ("What they used", "Q8", "QAT", "20 tok/s", "40 tok/s", "▲ 100%"):
        expect(used).to_contain_text(text)
    expect(tables).to_have_count(2)                                 # scores, then speed and use
    expect(tables.nth(1).locator("tbody tr").first).to_contain_text("40 tok/s▲ 100%")
    better, other = tables.nth(0).locator("tbody tr").nth(0), tables.nth(0).locator("tbody tr").nth(1)
    expect(better).to_contain_text("QAT")                           # on top, and each says how it compares with the other
    expect(better.locator(".move")).to_have_text(["▲ 10", "▲ 10"])
    expect(better.locator(".move.good")).to_have_count(2)
    expect(other.locator(".move.bad")).to_have_text(["▼ 10", "▼ 10"])
    expect(tables.locator(".heat")).to_have_count(0)                # the badges are the only colour
    expect(page.locator(".cmp-pick")).to_have_count(0)              # nothing to choose
    check(page)

    runs[2] = [small, qat]                                          # still none in both: the best of each, and you can choose
    page.reload()
    expect(tables.nth(0).locator(".cmp-rest")).to_contain_text("Small")
    expect(used).to_contain_text("40 tok/s")
    page.locator('[data-side="1"]').select_option("Small")
    expect(used).to_contain_text("80 tok/s")
    expect(page.locator('[data-side="1"]')).to_be_focused()

    runs[1] = [q8, small]                                           # one in both: that one first, others on request
    page.reload()
    expect(used).to_contain_text("Only the 1 model in both runs")
    expect(page.locator("[data-side]")).to_have_count(0)
    runs[1][1] = {**small, "speed": {**small["speed"], "items": 0}}      # it hasn't been asked anything there yet
    page.reload()
    expect(used).to_contain_text("▲ 100%")
    runs[1][1] = small
    page.reload()
    page.click("text=Any two models")
    expect(used).to_contain_text("▲ 100%")
    page.click("text=Same models >> nth=0")
    expect(used).not_to_contain_text("▲ 100%")
    expect(tables.locator(".move")).to_have_count(0)                         # as good as itself
    for width in (1280, 1000):
        page.set_viewport_size({"width": width, "height": 900})
        assert max(tables.evaluate_all("(all) => all.map((t) => t.scrollWidth - t.parentElement.clientWidth)")) <= 0
    check(page)


def test_comparing_a_run_where_a_model_failed(page, results):
    page.goto("/")
    report = page.evaluate("fetch('/api/runs/1/report').then((r) => r.json())")
    model = next(m for m in report["models"] if m["speed"]["items"])
    works = {**model, "model": "works", "info": {**model["info"], "gpu_avg_util": 30}}
    idle = {**works, "info": {**model["info"], "gpu_avg_util": 0}}
    failed = {**model, "model": CODE, "speed": {**model["speed"], "items": 0, "wrong": 0},
              "benchmarks": {}, "use_cases": {}, "overall": None}
    page.route("**/api/runs/1/report", lambda r: r.fulfill(json={**report, "models": [idle, failed]}))
    later = {"run": {**report["run"], "id": 2}, "models": [works, {**works, "model": CODE}]}
    page.route("**/api/runs/2/report", lambda r: r.fulfill(json=later))
    page.goto("/#/runs/1-2")
    expect(page.locator(".cmp-table").nth(1).locator("tbody tr")).to_have_count(4)
    expect(page.locator(".cmp-table").nth(1)).to_contain_text("30%")
    for word in ("NaN", "Infinity", "undefined"):
        expect(page.locator("#tab-runs")).not_to_contain_text(word)
    page.set_viewport_size({"width": 1000, "height": 900})
    spill = page.locator(".cmp-set").evaluate_all("(all) => all.map((t) => t.scrollWidth - t.closest('.card').clientWidth)")
    assert max(spill) <= 0
    check(page)


def test_sorting_by_energy(page):
    page.goto("/")
    page.locator("#lb-empty").wait_for()
    used = page.evaluate("""async () => { const { energyUsed } = await import("/static/js/limits.js");
        const run = { profile: "light", thinking: "off" };
        return [20, 60].map((energy_wh) => energyUsed({ ...run, speed: { energy_wh, asked: 178 } })); }""")
    assert used == [1, 3]                                           # in bolts


def test_a_profile_of_your_own_has_the_bars_of_one_as_long(page):
    page.goto("/")
    page.locator("#lb-empty").wait_for()
    bars = page.evaluate("""async () => {
        const { CFG } = await import("/static/js/core.js"), { profileMark } = await import("/static/js/ui.js");
        CFG.profiles.mine = { ...CFG.profiles.light, label: "Mine", builtin: false };
        return profileMark("mine").match(/ l(\\d)/)[1]; }""")
    assert bars == "1"


def test_no_server_yet(page, address):
    httpx.delete(f"{address}/api/backends/local", headers={"X-Benchlab": "1"}).raise_for_status()
    page.goto("/")
    page.click('nav [data-tab="newrun"]')
    expect(page.locator("#nr-models")).to_contain_text("Add one in Settings")
    check(page)


def test_a_failed_model_looks_failed(page, results):
    page.goto("/")
    page.click('nav [data-tab="runs"]')
    expect(page.locator("tr[data-run] .pill")).to_have_text(["✓Done", "1 failed"])
    page.click("tr[data-run]")
    expect(page.locator("#tab-runs h1 .pill")).to_have_text(["✓Done", "1 failed"])
    expect(page.locator("#rd-mosaic .mos-h .bad")).to_have_text("failed")


def test_score_columns_are_equally_wide(page, results):
    page.goto("/")
    expect(page.locator("#lb-table table")).to_be_visible()
    widths = page.locator("#lb-table th.col").evaluate_all("(all) => all.map((th) => th.getBoundingClientRect().width)")
    assert len(widths) > 1 and max(widths) - min(widths) <= 1


def test_logos_say_who_made_and_changed_a_model(page, results):
    page.goto("/")
    who = """async (id) => { const { maker, by } = (await import("/static/js/logos.js")).madeBy(id);
        return [maker?.file ?? null, by]; }"""
    for model, *expected in (("unsloth/gemma-4-26B-A4B-it-GGUF:Q8_0", "google", ""), ("Qwen/Qwen4-35B-A3B", "qwen", ""),
                             ("AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF", "qwen", "AtomicChat"),
                             ("mradermacher/Qwen4-abliterated-GGUF", "qwen", "mradermacher"),
                             ("mradermacher/Qwen4-GGUF", "qwen", ""),
                             ("lmstudio-community/gpt-oss-20b-GGUF", "openai", ""),
                             ("gemma4:e2b", "google", ""),
                             ("deepseek-ai/DeepSeek-R1-Distill-Qwen-8B", "deepseek", ""),
                             ("unsloth/Inkling-2-Mini-GGUF", "inkling", ""),
                             ("someone/dolphin-2.9-llama3-8b", "meta", "someone"), ("someone/my-model", None, "")):
        assert page.evaluate(who, model) == expected, model
    files = page.evaluate("""async () => { const js = await (await fetch("/static/js/logos.js")).text();
        const names = [...js.matchAll(/^  \\["(\\w+)", "/gm)].map((m) => m[1]);
        return Promise.all(names.map(async (n) => [n, (await fetch(`/static/logos/${n}.svg`)).status])); }""")
    assert len(files) == 35 and all(status == 200 for _, status in files), files
    expect(page.locator("#lb-table .mname .mlogo")).to_have_count(page.locator("#lb-table tr.click").count())
    assert page.problems == []


def test_servers_have_their_logo(page, results):
    page.goto("/")
    app = """async (server) => { const { file } = (await import("/static/js/logos.js")).serverApp(server);
        return (await fetch(`/static/logos/${file}.svg`)).ok && file; }"""
    for server, expected in (({"name": "studio", "kind": "unsloth"}, "unsloth"), ({"name": "x", "kind": "ollama"}, "ollama"),
                             ({"name": "LM Studio", "kind": "openai"}, "lmstudio"),
                             ({"name": "llama.cpp", "kind": "openai"}, "llamacpp"),
                             ({"name": "vllm-2", "kind": "openai"}, "vllm"), ({"name": "llama-box", "kind": "openai"}, "server"),
                             ({"name": "pc", "kind": "openai", "base_url": "http://127.0.0.1:1234/v1"}, "lmstudio"),
                             ({"name": "pc", "kind": "openai", "base_url": "http://127.0.0.1:12345"}, "server"),
                             ({"name": "unsloth"}, "unsloth")):
        assert page.evaluate(app, server) == expected, server
    assert page.evaluate("""async () => (await import("/static/js/logos.js")).serverApp({ name: "Strata" }).app""") == "Strata"
    for tab, logo in (("runs", "#runs-list .srv-cell"), ("settings", "#srv-list td"), ("newrun", "#nr-backend-logo")):
        page.click(f'nav [data-tab="{tab}"]')
        expect(page.locator(f"{logo} .mlogo").first).to_be_visible()
    assert page.problems == []


def test_new_run_says_who_published_a_model(page, results):
    ids = ("AtomicChat/Qwen4-GGUF:Q4_K_M", "qwen3:8b", "/models/unsloth/file.gguf")
    blank = {"backend": "local", "params": "", "quant": "", "size_bytes": 0, "loaded": False, "extra": {}}
    models = [{**blank, "id": i, "label": i} for i in ids]
    page.route("**/api/backends/local/status*", lambda r: r.fulfill(json={"ok": True, "error": "", "models": models}))
    page.goto("/#/new-run")
    expect(page.locator("#nr-models .model-row")).to_have_count(3)
    expect(page.locator("#nr-models .by")).to_have_text(["AtomicChat"])       # nothing is made up for the other two


def test_runs_can_be_filtered(page, results):
    page.goto("/")
    first = page.evaluate("fetch('/api/runs').then((r) => r.json())")[0]
    now, hour, day = time.time(), 3600, 86400
    runs = [{**first, "id": i, "parts": [i, i + 100], "status": status, "profile": profile, "thinking": thinking,
             "created": now - back * day,
             "elapsed": hours * hour,
             "models": [{**first["models"][0], "run_id": i, "model": m} for m in models]}
            for i, status, profile, thinking, back, hours, models in (
                (4, "done", "light", "off", 0, .2, ["unsloth/Qwen4-35B-A3B-GGUF"]),
                (14, "done", "medium", "low", 3, 2, ["google/gemma-4-E4B-it", "Qwen/Qwen4-35B-A3B"]),
                (5, "paused", "medium", "off", 20, 1, ["google/gemma-4-26B-it"]),
                (6, "done", "light", "off", 500, 9, ["openai/gpt-oss-20b"]))]
    page.route("**/api/runs", lambda r: r.fulfill(json=runs))
    page.click('nav [data-tab="runs"]')
    rows, clear = page.locator("#runs-list tr.click td:first-child"), page.locator("#rf-clear")
    expect(rows).to_have_text(["4", "14", "5", "6"])
    expect(clear).to_be_hidden()
    bar = page.locator("#runs-filter")
    text, pick = bar.get_by_label("Run number or model"), lambda label: bar.get_by_label(label, exact=True)
    for typed, found in (("14", ["14"]), ("#4", ["4"]), ("#105", ["5"]), ("qwen4", ["4", "14"]), ("Gemma 4", ["14", "5"]),
                         ("35b qwen", ["4", "14"])):
        text.fill(typed)
        expect(rows).to_have_text(found)
    text.fill("")
    for label, choice, found in (("Status", "Paused", ["5"]), ("Profile", "Medium", ["14", "5"]), ("Thinking", "Low", ["14"]),
                                 ("Date", "Today", ["4"]), ("Date", "Last 7 days", ["4", "14"]),
                                 ("Date", "Last 30 days", ["4", "14", "5"]),
                                 ("Duration", "1 to 3 hours", ["14", "5"]), ("Duration", "Over 8 hours", ["6"])):
        pick(label).select_option(choice)
        expect(rows).to_have_text(found)
        expect(page.locator("#rf-count")).to_have_text(f"{len(found)} of 4 runs")
        pick(label).select_option("")
    pick("Profile").select_option("Medium")
    text.fill("gpt")
    expect(page.locator("#runs-list")).to_have_text("No run fits these filters.")
    clear.click()
    expect(rows).to_have_count(4)
    assert page.problems == []


def test_every_button_has_an_icon(page, results):
    page.goto("/")
    for tab in PAGES:
        page.click(f'nav [data-tab="{tab}"]')
        page.wait_for_load_state("networkidle")
        bare = page.locator(".btn").evaluate_all("""(all) => all.filter((b) => !b.querySelector("svg, .spinner"))
            .map((b) => b.textContent).filter(Boolean)""")         # empty: drawn when its page opens
        assert bare == [], tab


def test_names_in_the_chart_can_be_chosen(page, results):
    page.goto("/")
    row = page.evaluate("fetch('/api/leaderboard').then((r) => r.json())")[0]
    models = {"best": (.9, 20), "middle": (.7, 40), "fast": (.5, 60), "worse": (.6, 30), "worst": (.5, 10)}      # score, speed
    rows = [{**row, "model": name, "overall": score, "speed": {**row["speed"], "tokens_per_sec": tps}}
            for name, (score, tps) in models.items()]
    page.route("**/api/leaderboard", lambda r: r.fulfill(json=rows))
    page.reload()
    expect(page.locator("#lb-scatter .pt .mlogo")).to_have_count(5)        # each model is drawn as its logo
    names, dots = page.locator("#lb-scatter .label"), page.locator("#lb-scatter .pt")
    button, only = page.locator(".sc-names summary"), page.get_by_label("Only the best trade-offs")
    reset = page.locator(".sc-names >> text=Reset")

    def shows(*expected):
        expect(names).to_have_count(len(expected))
        assert set(names.all_text_contents()) == set(expected)
        expect(dots).to_have_count(5)                               # a dot always stays
    shows("best", "middle", "fast")                                 # the dotted line, from the start
    expect(button).to_contain_text("2 hidden")
    button.click()
    expect(only).to_be_checked()
    expect(reset).to_be_disabled()
    page.get_by_role("checkbox", name="worse").check()
    shows("best", "middle", "fast", "worse")
    page.get_by_role("checkbox", name="fast").uncheck()
    shows("best", "middle", "worse")
    expect(only).not_to_be_checked()
    page.reload()                                                   # it's remembered
    shows("best", "middle", "worse")
    button.click()
    page.click(".sc-names >> text=Show all")
    shows(*models)
    only.check()
    shows("best", "middle", "fast")
    only.uncheck()
    shows(*models)
    reset.click()
    shows("best", "middle", "fast")
    expect(only).to_be_checked()                                    # and the menu stayed open
    assert page.problems == []


def test_the_server_that_ran_the_model_has_a_column(page, results):
    page.goto("/")
    row = page.evaluate("fetch('/api/leaderboard').then((r) => r.json())")[0]
    page.route("**/api/leaderboard", lambda r: r.fulfill(json=[{**row, "backend": b} for b in ("unsloth", "Strata", "my box")]))
    page.reload()
    cells = page.locator("#lb-table .srv-cell")
    expect(cells).to_have_text(["unsloth", "Strata", "my box"])
    expect(page.locator("#lb-table .mname .srv")).to_have_count(0)          # not said twice
    cells.nth(1).locator(".mlogo").hover()
    expect(page.locator("#tooltip")).to_have_text("Strata")
    check(page)
    page.click("#lb-cols summary")
    page.uncheck('#lb-cols input[value="server"]')
    expect(cells).to_have_count(0)
    expect(page.locator("#lb-table .mname .srv")).to_have_count(3)
    page.click("#lb-cols >> text=Reset")
    page.unroute("**/api/leaderboard")
    page.click('nav [data-tab="runs"]')
    page.click("tr[data-run]")
    expect(page.locator("#rd-table thead")).to_contain_text("Overall")
    expect(page.locator("#rd-table thead")).not_to_contain_text("Server")   # a run has only one


def test_columns_can_be_hidden_and_opened(page, results):
    page.goto("/")
    heads = page.locator("#lb-table thead")
    expect(heads).to_contain_text("Energy")
    expect(heads).not_to_contain_text("Computer")
    page.click("#lb-cols summary")
    page.uncheck('#lb-cols input[value="energy"]')
    page.check('#lb-cols input[value="computer"]')
    page.reload()
    expect(heads).to_contain_text("Computer")
    expect(heads).not_to_contain_text("Energy")
    page.click('#lb-table [data-uc="numbers"]')
    expect(heads).to_contain_text("Arithmetic")
    check(page)
    page.click("text=All task types")
    expect(heads).to_contain_text("Overall")
    page.click('nav [data-tab="runs"]')        # the same table, with the same columns
    page.click("tr[data-run]")
    expect(page.locator("#rd-table thead")).to_contain_text("Computer")


def test_says_when_a_restart_is_needed(page, app, monkeypatch):
    page.goto("/")
    page.locator("#lb-empty").wait_for()
    expect(page.locator("#restart")).to_be_hidden()
    now = settings_api.STARTED_WITH
    monkeypatch.setattr(settings_api, "STARTED_WITH", 0)
    page.reload()
    expect(page.locator("#restart-how")).to_be_visible()        # this server can't restart itself
    expect(page.locator("#restart-go")).to_be_hidden()
    app.state.shared.restart = lambda: setattr(settings_api, "STARTED_WITH", now)
    page.reload()
    expect(page.locator("#restart-how")).to_be_hidden()
    page.click("#restart-go")
    expect(page.locator("#restart")).to_be_hidden()             # it reloads by itself


def test_one_row_per_model_its_best_run(page, address):
    """Two full runs (Easy, Medium), and a small one that scored more: that one took fewer tests, so it isn't the best."""
    with httpx.Client(base_url=address, headers={"X-Benchlab": "1"}) as api:
        both = ["arithmetic", "calendar"]
        for profile, benches in (("light", both), ("medium", both), ("thorough", both[1:])):
            cfg = {"backend": "local", "models": [CODE], "profile": profile, "seed": 5, "benchmarks": benches}
            api.post("/api/runs", json={**cfg, "overrides": dict.fromkeys(benches, 12)}).raise_for_status()
            wait_until_idle(api)
        rows = api.get("/api/leaderboard").json()
    for r, overall in zip(rows, (1, 0.6, 0.5), strict=True):        # hard, medium, light
        r.update(overall=overall, off_thinking=0.9)
        r["speed"]["tokens_per_sec"] = 50           # the pretend model answers in one piece, which has no speed
    page.route("**/api/leaderboard", lambda route: route.fulfill(json=rows))
    page.goto("/")
    row, dots = page.locator("#lb-table tr.click"), page.locator("#lb-scatter .pt")
    for chip, shows in (("best", "Medium"), ("light", "Easy"), ("thorough", "Hard"), ("medium", "Medium")):
        page.click(f'#lb-profile [data-p="{chip}"]')
        expect(row).to_have_count(1)
        expect(row).to_contain_text(f"{shows} · run #")
        expect(dots).to_have_count(1)
    think, profile = page.locator("#lb-think .chip.active"), page.locator("#lb-profile .chip.active")
    page.click('#lb-think [data-t="latest"]')                   # of the profile that is chosen
    expect(row).to_contain_text("Medium · run #")
    page.click('#lb-profile [data-p="latest"]')                 # the newest, although it took fewer tests
    expect(row).to_contain_text("Hard · run #")
    page.reload()
    expect(row).to_contain_text("Hard · run #")
    page.click('#lb-think [data-t="best"]')                     # best and latest don't mix: the other one follows
    expect(row).to_contain_text("Medium · run #")
    expect(think).to_have_text("Best")
    expect(profile).to_have_text("Best")
    page.click('#lb-profile [data-p="medium"]')
    page.hover("#lb-table .eff-cell >> text=Min")               # it thought although thinking was Off
    expect(page.locator("#tooltip")).to_contain_text("in 90% of its answers")
    page.click('#lb-think [data-t="high"]')
    expect(page.locator("#lb-table")).to_contain_text("No model has a run with the Medium profile and thinking High yet")
    expect(dots).to_have_count(0)
    page.click('#lb-profile [data-p="light"]')                  # another profile: all its runs again, whatever their thinking
    expect(row).to_contain_text("Easy · run #")
    expect(think).to_have_text("Best")
    page.click('#lb-think [data-t="off"]')
    page.click('#lb-profile [data-p="latest"]')
    expect(row).to_contain_text("Hard · run #")
    expect(think).to_have_text("Latest")
    assert page.locator(".lb-filters .seg-l").all_text_contents() == ["Profile", "Thinking"]
    check(page)


AMBER, RED = "heat-amber", "heat-red"


def test_time_and_energy_are_coloured_by_what_is_expected(page):
    """The functions themselves, in the page: 178 Easy questions should take 15 to 30 minutes."""
    page.goto("/")
    page.locator("#lb-empty").wait_for()
    time_of = """async ([minutes, asked, profile, thinking]) => (await import("/static/js/limits.js"))
        .timeHeat({ profile, thinking, speed: { time_taken: minutes * 60, asked } })[0]"""
    colour = lambda *run: page.evaluate(time_of, run)  # noqa: E731
    light, dark = colour(14, 178, "light", "off"), colour(16, 178, "light", "off")
    assert (light, dark) == ("heat-light", "heat-dark")
    assert colour(30, 178, "light", "off") == dark
    assert AMBER in colour(59, 178, "light", "off") and RED in colour(61, 178, "light", "off")
    assert colour(80, 178, "light", "low") == dark                  # thinking takes longer
    assert AMBER in colour(29, 89, "light", "off")                  # half the questions, half the time
    assert colour(60, 510, "my_own", "off") == dark                 # like Medium
    energy_of = """async ([wh, asked, profile, thinking]) => (await import("/static/js/limits.js"))
        .energyCell({ profile, thinking, speed: { energy_wh: wh, asked } })"""

    def bolts(wh, asked=178, profile="light", thinking="off"):
        html = page.evaluate(energy_of, [wh, asked, profile, thinking])["html"]
        return [int(x) for x in re.findall(r"bolt b(\d)", html)], "bolts over" in html

    assert bolts(45) == ([4, 4, 1, 0, 0], False)
    assert bolts(3) == ([1, 0, 0, 0, 0], False)
    assert bolts(100) == ([4] * 5, False)                         # five are fine, more turn red
    assert bolts(132) == ([4] * 5, True)
    assert bolts(135, 510, "medium") == bolts(45)                   # each profile has its own
    assert bolts(135, 178, "light", "low") == bolts(45)             # thinking takes more
    assert bolts(67.5, 255, "medium") == bolts(45)                  # half the questions
    assert page.evaluate(energy_of, [132, 178, "light", "off"])["about"] == "132 Wh, expected < 100 Wh"
    assert bolts(None)[0] == []


def test_only_one_tooltip_at_a_time(page, results):
    page.goto("/")
    cell = page.locator("#lb-table tbody td[data-tip], #lb-table tbody td[data-tip-html]").first
    row = page.locator("#lb-table tbody tr[title]").first
    title = row.get_attribute("title")
    cell.hover()
    expect(page.locator("#tooltip")).to_be_visible()
    assert page.locator("#lb-table tbody tr[title]").count() == page.locator("#lb-table tbody tr.click").count() - 1
    page.mouse.move(2, 2)
    expect(page.locator("#tooltip")).to_be_hidden()
    expect(row).to_have_attribute("title", title)


def test_settings_sections_are_called_the_same_in_the_bar_above_them(page):
    page.goto("/#/settings")
    page.locator("#lim-form .lim").first.wait_for()
    names = page.evaluate("""() => [...document.querySelectorAll("#set-nav a")].map((a) =>
        [a.textContent.trim(), document.querySelector(`#${a.dataset.jump} h3`).textContent.trim()])""")
    assert len(names) == 10
    assert all(link == title for link, title in names), names


def test_what_the_graph_calls_good_and_fast(page, results):
    page.goto("/")
    rows = page.evaluate("fetch('/api/leaderboard').then((r) => r.json())")
    for r in rows:
        r["speed"]["tokens_per_sec"] = 30           # the pretend model answers in one piece, which has no speed
    page.route("**/api/leaderboard", lambda route: route.fulfill(json=rows))
    page.reload()
    expect(page.locator("#lb-scatter .zone-line")).to_have_count(2)
    lines = """() => [...document.querySelectorAll("#lb-scatter .zone-line")]
        .map((l) => l.getAttribute("x1") + "," + l.getAttribute("y1")).join(" ")"""
    before = page.evaluate(lines)
    page.click('nav [data-tab="settings"]')
    page.click('#set-nav >> text=Graph')
    reset, score, speed = page.locator("#graph-reset"), page.locator("#graph-score"), page.locator("#graph-speed")
    expect(reset).to_be_disabled()
    score.fill("100")
    page.click("#graph-save")
    expect(page.locator("#graph-msg")).to_contain_text("from 1 to 99")
    score.fill("70")
    speed.fill("20")
    page.click("#graph-save")
    expect(page.locator("#toast")).to_have_text("Saved")
    assert page.evaluate("fetch('/api/config').then((r) => r.json()).then((c) => c.limits.graph)") == {"score": 70, "speed": 20}
    page.click('nav [data-tab="leaderboard"]')
    page.wait_for_function(f"(before) => ({lines})() !== before", arg=before, timeout=5000)
    page.click('nav [data-tab="settings"]')
    page.click("#lim-reset")                                        # the colours are another setting
    expect(page.locator("#toast")).to_have_text("Back to the defaults")
    expect(speed).to_have_value("20")
    reset.click()
    expect(speed).to_have_value("50")
    expect(score).to_have_value("90")
    expect(reset).to_be_disabled()
    assert len(page.problems) == 1 and "400" in page.problems[0]      # the score of 100, refused


def test_limits_in_settings(page, results):
    page.goto("/")
    page.click('[data-help="rank"]')
    expect(page.locator("#lb-key")).to_contain_text("50+ tok/s")
    page.click("text=Change these")
    page.fill('[data-l="speed.0"]', "30")
    page.click("#lim-save")
    expect(page.locator("#lim-msg")).to_contain_text("each lower than the one before")
    page.fill('[data-l="speed.0"]', "200")
    page.select_option("#lim-energy", "numbers")
    expect(page.locator('[data-l="speed.0"]')).to_have_value("200")
    page.fill('[data-l="energy.light.1"]', "50")
    page.click("#lim-save")
    expect(page.locator("#toast")).to_have_text("Saved")
    page.click('nav [data-tab="leaderboard"]')
    expect(page.locator("#lb-key")).to_contain_text("200+ tok/s")
    expect(page.locator("#lb-key")).to_contain_text("up to 2× as much")
    cell = """async ([wh, asked, profile, thinking]) => { const { html, heat, about } = (await import("/static/js/limits.js"))
        .energyCell({ profile, thinking, speed: { energy_wh: wh, asked } }); return [html, heat, about]; }"""
    html, heat, about = page.evaluate(cell, [47, 178, "light", "off"])
    assert (html, heat, about) == ("47 Wh", "heat-dark", "Expected 25 Wh to 50 Wh for 178 questions on Easy")
    colours = [page.evaluate(cell, [wh, 178, "light", "off"])[1] for wh in (24, 99, 101)]
    assert colours == ["heat-light", "heat-amber", "heat-red"]
    for alike in ([120, 510, "medium", "off"], [120, 178, "light", "low"]):
        assert page.evaluate(cell, alike)[1] == "heat-dark"
    page.click('nav [data-tab="settings"]')
    page.click("#lim-reset")
    expect(page.locator('[data-l="speed.0"]')).to_have_value("50")
    check_text_only(page)


def check_text_only(page):
    page.wait_for_load_state("networkidle")
    assert [p for p in page.problems if "400" not in p] == []       # the refused save is the only one


def test_the_next_scheduled_run_is_shown_only_when_there_is_one(address, page):
    page.goto(address)
    page.wait_for_selector("#lb-empty:not(.hidden)")
    assert not page.is_visible("#next-pill")
    job = {"at": time.time() + 86400, "repeat": "daily", "config": {"backend": "local", "models": [CODE], "profile": "light"}}
    httpx.post(f"{address}/api/schedule", json=job, headers={"X-Benchlab": "1"}).raise_for_status()
    page.reload()
    expect(page.locator("#next-pill")).to_contain_text("Next run: tomorrow")
    page.click("#next-pill")
    expect(page.locator("#runs-head h1")).to_have_text("Runs")
    expect(page.locator("#sched-list .sched-row")).to_contain_text("every day")
    expect(page.locator("#sched-list .sched-row b")).to_contain_text("Tomorrow")
    assert page.locator("#sched-list .card").bounding_box()["height"] < 60       # all on one line
    page.click("#sched-list [data-unsched]")
    expect(page.locator("#next-pill")).to_be_hidden()


def test_a_scheduled_run_can_be_started_now(address, page):
    config = {"backend": "local", "models": [CODE], "profile": "light", "seed": 5, "benchmarks": ["arithmetic"]}
    with httpx.Client(base_url=address, headers={"X-Benchlab": "1"}) as api:
        sid = api.post("/api/schedule", json={"at": time.time() + 86400, "config": config}).raise_for_status().json()["id"]
        page.goto("/#/runs")
        page.click("#sched-list [data-begin]")
        expect(page.locator('#tabs [data-tab="live"]')).to_have_class(re.compile("active"))
        expect(page.locator("#next-pill")).to_be_hidden()
        wait_until_idle(api)
        assert api.get("/api/schedule").json() == []
        assert api.get("/api/runs").json()[0]["seed"] == 5
        assert api.post(f"/api/schedule/{sid}/start").status_code == 404     # it can't be started twice

        api.post("/api/schedule", json={"at": time.time() + 86400, "config": config}).raise_for_status()
        page.route("**/api/schedule/*/start", lambda r: r.fulfill(status=409, json={"detail": "A run is already in progress."}))
        page.goto("/#/runs")
        page.click("#sched-list [data-begin]")
        expect(page.locator("#toast")).to_contain_text("already in progress")
        expect(page.locator("#sched-list [data-begin]")).to_be_enabled()     # still there to try again
        page.click("#sched-list [data-unsched]")


def test_choices_from_when_it_was_called_localbench_are_kept(page):
    page.goto("/")
    page.evaluate("localStorage.clear(); localStorage['localbench.theme'] = 'dark'; localStorage['other'] = '1'")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert page.evaluate("({...localStorage})") == {"benchlab.theme": "dark", "other": "1"}


def test_one_card_whether_running_pausing_or_paused(page, results):
    page.goto("/#/live")                                            # the run has ended, so there is nothing live
    expect(page.locator("#live-idle")).to_be_visible()
    expect(page.locator("#live-box")).to_be_hidden()
    run = page.evaluate("fetch('/api/runs').then((r) => r.json())")[0]
    state = page.evaluate("fetch('/api/state').then((r) => r.json())")["state"]
    live = {"busy": True, "state": {**state, "paused": False, "finished": False}}
    page.route("**/api/state", lambda r: r.fulfill(json=live))
    page.reload()
    expect(page.locator("#lv-pause")).to_have_text("Pause")
    live["state"]["paused"] = True
    expect(page.locator("#lv-pause.pausing .spinner")).to_be_visible()
    expect(page.locator("#lv-bar")).to_have_class("paused moving")
    live["busy"], live["state"] = False, None                       # as after a restart
    page.route("**/api/runs", lambda r: r.fulfill(json=[{**run, "status": "paused"}]))
    page.reload()
    expect(page.locator("#lv-pause")).to_have_text("Resume")
    expect(page.locator("#lv-run")).to_contain_text("Paused")
    expect(page.locator("#lv-bar")).to_have_class("paused")
    assert not page.is_visible("#live-idle")
    page.unroute("**/api/runs")                                     # a newer run is finished: the page is for what is live
    page.reload()
    expect(page.locator("#live-idle")).to_be_visible()
    assert page.problems == []


LIVE = {"answers": [{"id": "a", "question": CODE, "text": CODE, "thought": "", "tokens": 1110, "speed": 26.52,
                     "read": 2529, "read_speed": 608.6, "context": 14696}], "on_gpu": 0.149,
        "computer": {"cpu": 57.2, "threads": 32, "ram_used": 44.7, "ram": 63.9, "gpu": 38, "vram_used": 7.25, "vram": 8,
                     "watts": 28.1, "degrees": 43}}


def test_live_numbers(page, results):
    page.goto("/")
    state = page.evaluate("fetch('/api/state').then((r) => r.json())")["state"] | {"finished": False, "phase": "running"}
    now = {**LIVE}
    page.route("**/api/state", lambda r: r.fulfill(json={"busy": True, "state": state}))
    page.route("**/api/live?*", lambda r: r.fulfill(json=now))
    page.goto("/#/live")
    page.reload()
    page.locator("#lv-mosaic button.cell").first.wait_for()
    box = page.locator("#lv-now")
    for text in ("26.5 tok/s", "25%", "3.6k / 14.4k", "7.3 of 8 GB", "28 W · 43 °C", "57%", "70%", "writing · 1,110 tokens",
                 "15% on the graphics card, 85% in memory", CODE):
        expect(box).to_contain_text(text)
    tiles = page.locator("#now-tiles > div")                        # every bar is as full as the number above it says
    bars = tiles.evaluate_all("(all) => all.slice(2).map((x) => [x.children[0], x.querySelector('.now-v'), x.querySelector('i')])"
                              ".map(([name, value, bar]) => [name.textContent, value.textContent, bar.style.width])")
    assert bars == [[name, f"{x}%", f"{x}%"] for name, x in (
        ("CPU load", 57), ("GPU load", 38), ("VRAM", 91), ("RAM", 70))]
    expect(page.locator(".now-ring .on")).to_have_attribute("stroke-dasharray", "24.8 200")
    check(page)
    now["guessed"] = True                                           # counted by Bench Lab, not said by the server
    for text in ("~26.5 tok/s", "~3.6k / 14.4k", "writing · ~1,110 tokens"):
        expect(box).to_contain_text(text)
    now["guessed"] = False
    now["answers"] = [{**LIVE["answers"][0], "id": "b", "text": "", "speed": None, "tokens": None}]
    expect(box).to_contain_text("reading the question · 2,529 tokens")
    now["answers"] = []
    expect(box).to_contain_text("checking the answer")
    drawn = page.locator(".now-line path:not(.zero)").get_attribute("d")
    assert drawn.count("M") == 1 and drawn.endswith(" 31.0") and "NaN" not in drawn      # one line, down at zero by now
    now |= {"on_gpu": None, "computer": dict.fromkeys(LIVE["computer"])}      # a Studio that says less
    expect(box).not_to_contain_text("GPU load")
    expect(box).not_to_contain_text("NaN")
    now.clear()                                                     # and one that says nothing any more
    expect(box).to_be_hidden()
    assert page.problems == []


def test_a_live_question_comes_with_its_picture(page, results):
    page.goto("/")
    state = page.evaluate("fetch('/api/state').then((r) => r.json())")["state"] | {"finished": False}
    state["phase"] = "checking that it can read pictures"
    dot = "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='900' height='900'/>"
    answer = {**LIVE["answers"][0], "question": "What colour is this?", "pictures": [dot]}
    page.route("**/api/state", lambda r: r.fulfill(json={"busy": True, "state": state}))
    page.route("**/api/live?*", lambda r: r.fulfill(json={**LIVE, "answers": [
        answer | ({"question": None, "pictures": None} if r.request.url.endswith(f"have={answer['id']}") else {})]}))
    page.goto("/#/live")
    page.reload()
    question, pictures = page.locator("#now-q"), page.locator("#now-q img")
    expect(page.locator("#now-doing")).to_have_text("checking that it can read pictures")
    expect(question).to_have_text("")                               # that test isn't one of the questions
    state["phase"], answer["id"], answer["question"] = "running", "b", "How many dogs?"
    expect(question).to_contain_text("How many dogs?")
    expect(pictures).to_have_count(1)
    assert pictures.evaluate("(i) => i.decode().then(() => i.offsetHeight)") == 150
    answer |= {"id": "c", "pictures": []}                            # the same words, without a picture
    expect(pictures).to_have_count(0)
    assert page.problems == []


def test_the_whole_question_and_answer_can_be_read_live(page, results):
    page.goto("/")
    state = page.evaluate("fetch('/api/state').then((r) => r.json())")["state"] | {"finished": False, "phase": "running"}
    config_now = page.evaluate("fetch('/api/config').then((r) => r.json())")
    config_now["backends"][0]["kind"] = "unsloth"
    lines = lambda word, n: "\n".join(f"{word} {i}" for i in range(n))  # noqa: E731
    answer = {**LIVE["answers"][0], "question": lines("question", 300), "thought": lines("thought", 50), "text": ""}
    page.route("**/api/config", lambda r: r.fulfill(json=config_now))
    page.route("**/api/state", lambda r: r.fulfill(json={"busy": True, "state": state}))
    page.route("**/api/live?*", lambda r: r.fulfill(json={**LIVE, "answers": [
        {**answer, "question": None if r.request.url.endswith(f"have={answer['id']}") else answer["question"]}]}))
    page.goto("/#/live")
    page.reload()
    question, box = page.locator("#now-q"), page.locator("#now-a")
    where = lambda el: el.evaluate("(e) => [e.scrollTop, e.scrollHeight - e.clientHeight - e.scrollTop]")  # noqa: E731
    expect(box).to_contain_text("thought 49")
    expect(page.locator("#now-doing")).to_contain_text("thinking")
    answer["text"] = lines("answer", 100)
    expect(box).to_contain_text("answer 99")
    expect(box).to_contain_text("thought 0")                        # the thinking stays, above the answer
    expect(question).to_contain_text("question 299")                # all of it, and it stays after it was sent once
    assert where(question)[0] == 0 and where(box)[1] < 5            # the question from its start, the answer at its newest line
    question.evaluate("(e) => (e.scrollTop = 500)")
    box.evaluate("(e) => (e.scrollTop = 40)")                       # reading back: it stays where you are
    answer["text"] = lines("answer", 200)
    expect(box).to_contain_text("answer 199")
    assert where(box)[0] == 40 and where(question)[0] == 500
    box.evaluate("(e) => (e.scrollTop = e.scrollHeight)")           # back at the end: it follows again
    answer["text"] = lines("answer", 300)
    expect(box).to_contain_text("answer 299")
    assert where(box)[1] < 5
    answer |= {"id": "next", "question": lines("other", 100), "thought": "", "text": "short"}
    expect(question).to_contain_text("other 99")
    expect(box).to_have_text("short")
    assert where(question)[0] == 0
    assert page.problems == []


def test_a_finished_run_offers_to_retry_its_failed_questions(page, results):
    page.goto("/")
    run = page.evaluate("fetch('/api/runs').then((r) => r.json())")[0]
    run |= {"n_errors": 1, "models": [{**m, "status": "done"} for m in run["models"]]}
    page.route("**/api/runs", lambda r: r.fulfill(json=[run]))
    page.goto("/#/runs")
    expect(page.get_by_role("button", name="Retry 1 question")).to_be_visible()
    expect(page.locator("tr[data-run]")).to_contain_text(f"{run['n_results'] - 1} of {run['n_results']}")
    run["n_errors"] = 0                                             # nothing missed, so nothing about it
    page.reload()
    expect(page.locator("tr[data-run]")).to_be_visible()
    expect(page.locator("[data-resume]")).to_have_count(0)
    expect(page.locator("tr[data-run]")).not_to_contain_text(" of ")
    assert page.problems == []


def test_a_run_on_two_servers(page, results):
    page.goto("/")
    get = lambda what: page.evaluate("(u) => fetch(u).then((r) => r.json())", f"/api/runs{what}")  # noqa: E731
    run, report, squares = get("")[0], get("/1/report"), get("/1/mosaic")
    names = {1: ("Strata", "Qwen Qwen4-35B-A3B UD-Q4_K_XL"), 2: ("unsloth", "unsloth/Qwen4-35B-A3B-GGUF")}

    def twice(model):      # the model that answered, as each server calls it
        return [{**model, "run_id": i, "backend": server, "model": name} for i, (server, name) in names.items()]

    two = {**run, "parts": [1, 2], "backends": ["Strata", "unsloth"], "models": twice(run["models"][0])}
    page.route("**/api/runs", lambda r: r.fulfill(json=[two]))
    good = next(m for m in report["models"] if m["speed"]["items"])
    page.route("**/api/runs/*/report", lambda r: r.fulfill(json={"run": two, "models": twice(good)}))
    asked = next(m for m in squares["models"] if m["cells"])
    page.route("**/api/runs/*/mosaic", lambda r: r.fulfill(json={**squares, "models": twice(asked)}))
    wanted = []

    first = page.evaluate("(q) => fetch('/api/result?' + new URLSearchParams(q)).then((r) => r.json())",
                          {**{k: squares["last"][k] for k in ("model", "bench", "item_id")}, "run_id": 1})
    page.route("**/api/result?*", lambda r: (wanted.append(re.search(r"run_id=(\d+)", r.request.url)[1]), r.fulfill(json=first)))
    page.goto("/#/runs")
    row = page.locator("#runs-list tr.click")
    expect(row).to_have_count(1)
    expect(row.locator(".srv-cell")).to_have_text("Strataunsloth")
    expect(row.locator(".mname-in")).to_have_text("Qwen4-35B-A3B")
    page.goto("/#/runs/2")
    expect(page.locator("#run-detail h1")).to_contain_text("Run #1")
    expect(page).to_have_url(re.compile("#/runs/1$"))
    expect(page.locator("#rd-table .srv-cell")).to_have_text(["Strata", "unsloth"])
    for i, server in enumerate(("Strata", "unsloth")):       # each square opens the answer of its own server
        strip = page.locator("#rd-mosaic .mos-model").nth(i)
        expect(strip.locator(".mos-h")).to_contain_text(server)
        strip.locator("button.cell").first.click()
        expect(page.locator("#rd-mosaic button.sel")).to_have_count(1)
        expect(page.locator("#rd-det .det-full")).to_be_visible()
        page.wait_for_load_state("networkidle")
        assert wanted[-1] == str(i + 1)
    gone = []
    page.route(re.compile(r"/api/runs/\d+$"), lambda r: (gone.append(r.request.url[-1]), r.fulfill(json={})))
    page.on("dialog", lambda d: (gone.append(d.message), d.accept()))
    page.click("#rd-del")
    expect(page.locator("#runs-list")).to_be_visible()
    assert gone == ["Delete run #1 and all its answers, from Strata and unsloth? This can't be undone.", "1", "2"]
    assert page.problems == []


def test_the_runs_list_names_one_model_and_counts_the_rest(page, results):
    page.goto("/")
    run = page.evaluate("fetch('/api/runs').then((r) => r.json())")[0]
    run["models"] = [{**run["models"][0], "model": f"model-{i}"} for i in range(1, 51)]
    page.route("**/api/runs", lambda r: r.fulfill(json=[run]))
    page.goto("/#/runs")
    cell = page.get_by_role("cell", name="model-1 +49", exact=True)
    cell.hover()
    expect(page.locator("#tooltip")).to_contain_text("model-50")
    assert page.problems == []


def test_the_leaderboard_shows_how_far_a_model_is(page, results):
    page.goto("/")
    rows = page.evaluate("fetch('/api/leaderboard').then((r) => r.json())")
    row = rows[0]
    asked = row["speed"]["items"]
    others = [{**row, "model": f"local/{st}", "status": st, "run": 90, "number": 90}
              for st in ("running", "paused", "failed", "interrupted")]
    plan = {"benches": [{"key": "arithmetic", "name": "Arithmetic", "n": asked + 60, "vision": False, "tools": False}],
            "models": [{"model": r["model"], "cells": {}} for r in others]}
    page.route("**/api/leaderboard", lambda r: r.fulfill(json=others))
    page.route("**/api/runs/90/mosaic", lambda r: r.fulfill(json=plan))
    page.reload()
    expect(page.locator("#lb-table .state")).to_have_count(4)
    expect(page.locator("#lb-table .pill")).to_have_count(0)
    running = page.locator("#lb-table tr", has_text="running")
    expect(running).to_contain_text(f"run #90 · {asked} of {asked + 60}")
    color = "(e) => getComputedStyle(e).color"
    assert running.locator(".so-far").evaluate(color) == running.locator(".state").evaluate(color)
    running.locator(".state").hover()
    expect(page.locator("#tooltip")).to_contain_text("In progress right now")
    assert page.problems == []


def test_durations_go_up_to_days(page, results):
    page.goto("/")
    seconds = [0, 59, 60, 599, 640, 3599, 3600, 27060, 86399, 86400, 129600, 129600 + 7000, 863999, 864000, 1300 * 3600]
    shown = page.evaluate("async (all) => all.map((await import('/static/js/core.js')).fmtDur)", seconds)
    assert shown == ["0s", "59s", "1m 0s", "9m 59s", "11 min", "1h", "1h", "7h 31m", "1d", "1d", "1d 12h", "1d 14h",
                     "10 days", "10 days", "54 days"]
    assert [duration(s) for s in seconds] == shown


def test_long_names_are_cut_in_the_rankings(page, results):
    page.goto("/")
    row = page.evaluate("fetch('/api/leaderboard').then((r) => r.json())")[0]
    names = ["Gemma-4-E4B-Uncensored-HauhauCS-Aggressive", "Qwen4-35B-A3B-Uncensored", "A-very-long-model-name-with-one-end",
             "A-very-long-model-name-with-another-end"]
    page.route("**/api/leaderboard", lambda r: r.fulfill(json=[{**row, "model": f"local/{n}"} for n in names]))
    page.reload()
    shown = page.locator("#lb-table .mname button")
    expect(shown).to_have_text(["Gemma-4-E4B-Uncensored-H…", *names[1:]])      # two that would look the same stay whole
    expect(page.locator("#lb-table .mname").first).to_have_attribute("title", re.compile(names[0]))
    assert page.problems == []


def test_the_quant_comes_after_the_question_count(page, results):
    page.goto("/")
    row = page.evaluate("fetch('/api/leaderboard').then((r) => r.json())")[0]
    quants = {"UD-Q4_K_XL": "Q4", "UD-Q8_K_XL": "Q8", "Q4_0": "Q4", "IQ2_XXS": "IQ2", "MXFP4": "MXFP4",
              "NVFP4": "NVFP4", "BF16": "BF16", "4.25bpw": "4.25bpw", "Compact": "Compact", None: ""}
    rows = [{**row, "model": f"local/model-{i}", "info": {**row["info"], "gguf_variant": q}} for i, q in enumerate(quants)]
    page.route("**/api/leaderboard", lambda r: r.fulfill(json=rows))
    page.reload()
    under = page.locator("#lb-table .of-run")
    expect(under).to_have_text([re.compile(rf" q{f' · {short}' if short else ''}$") for short in quants.values()])
    under.first.locator("span").last.hover()
    expect(page.locator("#tooltip")).to_have_text("Quantization: UD-Q4_K_XL. About 4 bits for each of the model's numbers.")
    says = page.evaluate("(all) => import('/static/js/core.js').then((m) => all.map(m.quantTip))", [q for q in quants if q])
    assert [q for q, text in zip(quants, says) if text == f"Quantization: {q}"] == [], "each one is explained"
    assert "16 bits" in says[-3] and "Strata" in says[-1] and "smarter" in says[3]
    assert page.problems == []


def test_one_crown_per_column(page, results):
    page.goto("/")
    row = page.evaluate("fetch('/api/leaderboard').then((r) => r.json())")[0]
    uc = next(iter(row["use_cases"]))
    scores = [("second", 0.8, 1), ("first", 0.9, 1), ("third", 0.3, 0.2)]          # name, overall, this column
    models = [{**row, "model": f"local/{name}", "overall": overall,
               "use_cases": {uc: {**row["use_cases"][uc], "score": score}}}
              for name, overall, score in scores]
    page.route("**/api/leaderboard", lambda r: r.fulfill(json=models))
    page.reload()
    expect(page.locator("#lb-table .crown")).to_have_count(1)
    expect(page.locator("#lb-table tr", has=page.locator(".crown"))).to_contain_text("first")
    models[1]["status"] = "running"
    page.reload()
    expect(page.locator("#lb-table .state")).to_have_count(1)
    expect(page.locator("#lb-table tr", has=page.locator(".crown"))).to_contain_text("second")
    assert page.problems == []


def test_a_deleted_run_leaves_the_list(page, results):
    page.goto("/")
    run = page.evaluate("fetch('/api/runs').then((r) => r.json())")[0]
    runs = [run]
    page.route("**/api/runs", lambda r: r.fulfill(json=runs))
    page.route(f"**/api/runs/{run['id']}", lambda r: (runs.clear(), r.fulfill(json={})))
    page.on("dialog", lambda d: d.accept())
    page.goto("/#/runs")
    page.click("#runs-list [data-del]")
    expect(page.locator("#runs-list tr.click")).to_have_count(0)
    assert page.problems == []


def test_a_run_can_be_deleted_from_its_own_page(page, results):
    page.goto("/")
    run = page.evaluate("fetch('/api/runs').then((r) => r.json())")[0]
    runs, sure, refused, asked = [run], [False], [True], []

    def delete(route):
        if refused[0]:
            return route.fulfill(status=409, json={"detail": "This run is in progress."})
        runs.clear()
        route.fulfill(json={})
    page.route("**/api/runs", lambda r: r.fulfill(json=runs))
    page.route(f"**/api/runs/{run['id']}", delete)
    page.on("dialog", lambda d: (asked.append(d.message), d.accept() if sure[0] else d.dismiss()))
    page.goto(f"/#/runs/{run['id']}")
    page.click("#rd-del")                                           # changed your mind
    assert len(asked) == 1 and "can't be undone" in asked[0] and runs
    sure[0] = True
    page.click("#rd-del")
    expect(page.locator("#toast")).to_have_text("This run is in progress.")
    expect(page.locator("#run-detail h1")).to_be_visible()
    refused[0] = False
    page.click("#rd-del")
    expect(page.locator("#toast")).to_have_text(f"Run #{run['id']} deleted")
    expect(page).to_have_url(re.compile(r"/#/runs$"))
    expect(page.locator("#runs-list tr.click")).to_have_count(0)


def test_new_run_opens_on_the_server_you_used_last(page):
    page.goto("/")
    config = page.evaluate("fetch('/api/config').then((r) => r.json())")
    first = config["backends"][0]
    config["backends"] = [first, {**first, "name": "second"}, {**first, "name": "third"}]
    asked = []
    page.route("**/api/config", lambda r: r.fulfill(json=config))
    page.route("**/api/backends/*/*", lambda r: (asked.append(r.request.url.split("/")[5]),
                                                 r.fulfill(json={"ok": True, "models": []})))
    page.goto("/#/new-run")
    page.reload()
    server = page.locator("#nr-backend")
    expect(server).to_have_value(first["name"])
    server.select_option("second")
    page.wait_for_timeout(200)
    asked.clear()
    page.reload()
    expect(server).to_have_value("second")
    page.wait_for_timeout(300)
    assert set(asked) == {"second"}                                 # nothing waits for the first one
    config["backends"].pop(1)                                       # it was removed in Settings
    page.reload()
    expect(server).to_have_value(first["name"])
    assert page.problems == []


def test_every_page_has_its_own_address(page, results):
    page.goto("/")
    expect(page.locator("#lb-table table")).to_be_visible()
    page.click('nav [data-tab="newrun"]')
    assert page.url.endswith("/#/new-run")
    page.click('nav [data-tab="runs"]')
    page.click("#runs-list tr.click .chev")
    expect(page.locator("#run-detail h1")).to_contain_text("Run #1")
    assert page.url.endswith("/#/runs/1")
    page.reload()
    expect(page.locator("#run-detail h1")).to_contain_text("Run #1")
    page.go_back()
    expect(page.locator("#runs-list table")).to_be_visible()
    page.go_back()
    expect(page.locator("#tab-newrun")).to_be_visible()
    page.go_back()
    expect(page.locator("#lb-table table")).to_be_visible()
    assert page.problems == []
    page.goto("/#/runs/99")                                         # deleted since
    expect(page).to_have_url(re.compile(r"/#/runs$"))
    expect(page.locator("#runs-list table")).to_be_visible()
    page.goto("/#/nonsense")
    page.reload()
    expect(page.locator("#lb-table table")).to_be_visible()
    assert "#" not in page.url


def test_new_columns_start_off_and_your_own_choice_is_kept(page, results):
    page.goto("/")
    page.evaluate("""localStorage.setItem("benchlab.columns", '{"speed": false, "computer": true, "elsewhere": false}')""")
    page.reload()
    page.click("#lb-cols summary")
    shown = lambda k: page.is_checked(f'#lb-cols input[value="{k}"]')  # noqa: E731
    assert [k for k in ("wrong", "speed", "computer", "time", "questions", "profile") if shown(k)] == ["computer", "time"]
    under = page.locator("#lb-table .of-run").first
    expect(under).to_have_text(re.compile(r"^Easy · run #\d+ · [\d,]+ q$"))
    page.check('#lb-cols input[value="questions"]')
    expect(under).to_have_text(re.compile(r"^Easy · run #\d+$"))              # not said twice
    page.check('#lb-cols input[value="profile"]')
    assert page.evaluate("JSON.parse(localStorage['benchlab.columns']).elsewhere") is False       # another table's column
    page.reload()
    expect(page.locator("#lb-table thead")).to_contain_text("Questions")
    expect(page.locator("#lb-table thead")).to_contain_text("Duration")
    expect(page.locator("#lb-table tbody tr").first).to_contain_text("Easy")
    expect(page.locator("#lb-table thead")).not_to_contain_text("Speed")
    page.click("#lb-cols summary")
    page.click("#lb-cols >> text=Reset")                             # the columns it ships with, whatever you had before
    page.reload()
    page.click("#lb-cols summary")
    assert [k for k in ("wrong", "speed", "computer", "time", "questions", "profile") if shown(k)] == ["speed", "time"]
    expect(page.locator("#lb-cols >> text=Reset")).to_be_disabled()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_best_green_is_the_lighter_one_in_both_themes(page, results, theme):
    page.goto("/")
    page.evaluate("t => (document.documentElement.style.colorScheme = t)", theme)
    brightness = """(name) => {
      const box = document.createElement("i"), c = document.createElement("canvas").getContext("2d");
      const paint = (color) => {
        box.style.background = color; c.fillStyle = getComputedStyle(box).backgroundColor; c.fillRect(0, 0, 1, 1);
      };
      document.body.append(box); paint("var(--surface-1)"); paint(`var(${name})`); box.remove();
      return c.getImageData(0, 0, 1, 1).data.slice(0, 3).reduce((a, b) => a + b);
    }"""
    assert page.evaluate(brightness, "--heat-best") > page.evaluate(brightness, "--heat-good") + 40
