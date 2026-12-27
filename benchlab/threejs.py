"""three.js for the 3D tasks: a local copy of the library, tidying a model's page, and opening it in a real browser.

The page is opened by a separate process (three_check.py) in headless Chromium, with no network at all.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from . import sandbox, toolchains
from .config import TOOLS_DIR
from .datasets_dl import DatasetDownloadError, download

logger = logging.getLogger(__name__)
VERSION = "0.170.0"
URL = f"https://registry.npmjs.org/three/-/three-{VERSION}.tgz"
SHA256 = "4a608a355dcaba72e0e5383cdc814303f5b6060b43c238cdf6932dceb699238d"
IMPORT_MAP = ('<script type="importmap">{"imports":{"three":"/three/three.js","three/addons/":"/three/addons/",'
              '"three/examples/jsm/":"/three/addons/"}}</script>')


LIBRARY = TOOLS_DIR / f"threejs-{VERSION}"


def prepare(log=logger.info) -> None:
    """Get three.js (once) and the browser the pages are opened in. RuntimeError says why it can't."""
    if not (LIBRARY / "ready").exists():
        log("Downloading three.js (only this once)...")
        try:
            tgz = download(URL, TOOLS_DIR / "downloads" / f"three-{VERSION}.tgz", sha256=SHA256)
            with tarfile.open(tgz) as t:
                t.extractall(LIBRARY, filter="data", members=[
                    m for m in t if m.isfile() and (m.name in ("package/build/three.module.js", "package/build/three.cjs",
                                                               "package/LICENSE") or m.name.startswith("package/examples/jsm/"))])
        except (OSError, DatasetDownloadError, tarfile.TarError) as e:
            raise RuntimeError(f"three.js couldn't be downloaded: {e}") from e
        tgz.unlink()
        (LIBRARY / "ready").touch()
    toolchains.ensure("browser", log)
    if why := _browser_problem():
        raise RuntimeError(f"the browser for the 3D tasks doesn't start: {why}")


_works = False


def _browser_problem() -> str:
    global _works
    if _works:       # only good news is remembered: what's missing may be installed meanwhile
        return ""
    try:
        why = try_page("<!DOCTYPE html><p>hello</p>", []).get("problem", "")
    except RuntimeError as e:
        return str(e)
    _works = not why
    return why


def library_file(path: str) -> bytes | None:
    """/three/<path>: three.js (the module), three-global.js (old-style window.THREE) and addons/..."""
    lib = LIBRARY / "package"
    if path in ("three.js", "core.js"):
        f = lib / "build" / "three.module.js"
    elif path == "three-global.js":
        f = lib / "build" / "three.cjs"
        if f.is_file():
            return (b"(function(){var module={exports:{}},exports=module.exports;\n" + f.read_bytes()
                    + b"\nwindow.THREE=Object.assign({},module.exports);if(window.__lbHook)window.__lbHook(window.THREE);})();")
    elif path.startswith("addons/"):
        base = (lib / "examples" / "jsm").resolve()
        f = (base / path[7:]).resolve()
        if not f.is_relative_to(base):
            return None
    else:
        return None
    return f.read_bytes() if f.is_file() else None


def _local_three(found: re.Match) -> str:
    """The local address of a three.js file that a page wanted from the internet."""
    before, url = found[1] or "", found[2]
    if "/examples/jsm/" in url:
        return before + "/three/addons/" + url.split("/examples/jsm/", 1)[1]
    if "three" not in url:
        return found[0]
    for ending, local in ((".module.js", "/three/three.js"), (".module.min.js", "/three/three.js"),
                          ("three.js", "/three/three-global.js"), ("three.min.js", "/three/three-global.js")):
        if ending in url and not (before and "global" in local):
            return before + local + url.split(ending, 1)[1]
    return before + "three" if before else url


def page_from(answer: str) -> str:
    """The web page in a model's answer, pointed at the local three.js whatever address it used. A model can answer anything,
    so nothing in here may take long on a strange text: every pattern goes through it once."""
    blocks = re.findall(r"```[ \t]*+(\w*+)[^\n]*+\n(.*?)(?:```|\Z)", answer, re.S)
    html = [b for lang, b in blocks if "<script" in b.lower() or lang.lower() == "html"]
    if html:
        page = max(html, key=len)
    elif "<script" in answer.lower():
        page = answer[answer.lower().find("<"):]
    elif blocks:
        code = max((b for _, b in blocks), key=len)
        page = f'<!DOCTYPE html><html><body><script type="module">\n{code}\n</script></body></html>'
    else:
        return ""
    tags = re.split(r"(?=<script\b)", page, flags=re.I)
    after = lambda tag: re.split("</script>", tag, maxsplit=1, flags=re.I)[-1]  # noqa: E731
    page = "".join(after(tag) if re.match(r"<script[^>]*importmap", tag, re.I) else tag for tag in tags)
    page = re.sub(r"(from\s*+[\"'])?(https?://[^\"'\s]++)", _local_three, page)
    head = re.search(r"<head[^>]*+>", page, re.I)
    at = head.end() if head else (m.end() if (m := re.search(r"<html[^>]*+>|<!doctype[^>]*+>", page, re.I)) else 0)
    return page[:at] + "\n" + IMPORT_MAP + page[at:]


def try_page(page: str, steps: list) -> dict:
    """Open the page, follow the steps, return {"errors", "snaps", "png", "problem"}."""
    if sandbox.SERVICE:
        found = sandbox.ask_service("/page", {"page": page, "steps": steps}, 120)
    else:
        found = check(page, steps)
    if found.get("png"):
        found["png"] = base64.b64decode(found["png"])
    return found


def check(page: str, steps: list, user: int = 0, folder: str = "") -> dict:
    """Run the checker in a process of its own. In the sandbox container it gets a user of its own too, and the container
    is what seals it off; elsewhere the browser's own sandbox does."""
    cmd = [sys.executable, "-m", "benchlab.three_check"]
    job = json.dumps({"page": page, "steps": steps, "sandbox": not user}).encode()
    env = {"PLAYWRIGHT_BROWSERS_PATH": str(toolchains.browser_dir()), "BENCHLAB_TOOLS": str(TOOLS_DIR)}
    try:
        if user:
            p = sandbox.sealed(cmd, folder, env, 60, sandbox.limits_for(300, 200, NPROC=1024), user=user, stdin=job, merge=False)
        else:
            keep = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TMPDIR")}
            # a browser that froze can't clear up its own files
            with tempfile.TemporaryDirectory(prefix="lb_3d_", ignore_cleanup_errors=True) as tmp:
                p = sandbox.run(cmd, 60, job, env={**keep, **env, "TMPDIR": tmp}, cwd=Path(__file__).parent.parent)
    except subprocess.TimeoutExpired:
        return {"problem": "the page froze the browser", "errors": [], "snaps": {}}
    if p.returncode:
        raise sandbox.SandboxError("the 3D checker failed: " + p.stderr.decode("utf-8", "replace")[-400:])
    return json.loads(p.stdout)
