"""Runs code that models wrote, sealed off: no network, no access to your files, limited time, memory and processor use.

On plain Linux each program gets an empty disk and network of its own (seal.py). In Docker the programs run in a second
container that has no network at all; this module then passes the work on to it (sandbox_service.py). Without either, the
tests that run code are left out: model-written code is never run unprotected.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path

import httpx

from .config import TOOLS_DIR
from .toolchains import Found, locate

logger = logging.getLogger(__name__)
SERVICE = os.environ.get("BENCHLAB_SANDBOX")        # the sandbox container's socket, when there is one
_SEAL = str(Path(__file__).with_name("seal.py"))
FOLDERS = ("lb_root_", "lb_sbx_", "lb_3d_")      # how our temporary folders are called
_GB, _MB = 1024**3, 1024**2
_MAX_OUTPUT = 32 * _MB
# Inside the sandbox container: compiling has a user of its own, and so does every program running at the same time
_BUILDER = 20000
_users: queue.Queue[int] | None = None
_building = threading.Lock()       # one at a time, as clearing up after one build would end the others
_FILES = {"python": "prog.py", "js": "prog.js", "go": "prog_test.go", "rs": "prog.rs", "elixir": "prog.exs"}


class SandboxError(RuntimeError):
    """Code can't be run safely here. Says why, in words for the user."""


def become_service() -> None:
    """This process is the sandbox container's service: separate programs by user instead of by namespaces."""
    global _users
    _users = queue.Queue()
    for n in range(1, 65):
        _users.put(_BUILDER + n)
    cache = _go_cache()              # made before any program runs, so none of them can own it
    cache.mkdir(exist_ok=True)
    os.chown(cache, _BUILDER, _BUILDER)


def _go_version(program: str) -> str:
    """Of the language, for go.mod: with an older one Go goes by that one's rules, and a right answer can fail."""
    try:
        return re.match(r"go(1\.\d+)", Path(program).resolve().parent.parent.joinpath("VERSION").read_text()).group(1)
    except (OSError, AttributeError):
        return "1.22"


def _go_cache() -> Path:
    """Go's own library is compiled once and kept. Compiling runs no model code, so programs can share it."""
    return Path(tempfile.gettempdir() if _users else TOOLS_DIR, "go-cache")


def limits_for(cpu: int, file_mb: int, **more: int) -> dict:
    return {"CPU": cpu, "FSIZE": file_mb * _MB, "CORE": 0, **more}


def run(cmd: list[str], timeout: float, stdin: bytes = b"", merge: bool = False, stop: int = signal.SIGKILL,
        **popen) -> subprocess.CompletedProcess:
    """subprocess.run for programs that may misbehave: what they print goes to a file and only its end is read, so an endless
    print can't fill the memory, and a program left running with our output open can't keep us waiting."""
    with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        given.write(stdin)
        given.seek(0)
        p = subprocess.Popen(cmd, start_new_session=True, stdin=given, stdout=out, stderr=subprocess.STDOUT if merge else err,
                             **popen)
        try:
            p.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, stop)       # our own process group only
            p.wait()
            raise
        return subprocess.CompletedProcess(cmd, p.returncode, _end_of(out), _end_of(err))


def _end_of(f) -> bytes:
    f.seek(max(0, f.seek(0, os.SEEK_END) - _MAX_OUTPUT))
    return f.read()


def sealed(cmd: list[str], folder: str, env: dict, timeout: float, limits: dict, reads: tuple = (), writes: tuple = (),
           user: int = 0, stdin: bytes = b"", merge: bool = True) -> subprocess.CompletedProcess:
    """Run a program sealed off, able to write only to `folder` and `writes`. `merge` puts its errors with its output.
    Raises subprocess.TimeoutExpired, or SandboxError if it can't be sealed off."""
    marker = f"benchlab-sandbox-{secrets.token_hex(16)}:"      # new each time, so a program can't pretend that sealing failed
    job = {"cmd": cmd, "cwd": folder, "limits": limits, "marker": marker,
           "env": {"HOME": folder, "TMPDIR": f"{folder}/tmp", "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin", **env}}
    seal = [sys.executable, "-I", "-S", _SEAL]
    os.makedirs(f"{folder}/tmp", exist_ok=True)
    if user:
        for d, _, files in os.walk(folder):
            for path in (d, *(os.path.join(d, f) for f in files)):
                os.chown(path, user, user, follow_symlinks=False)
        try:
            p = run([*seal, json.dumps({**job, "uid": user})], timeout, stdin, merge)
        finally:                               # nothing it started or left behind may outlive it
            done = run([*seal, json.dumps({"uid": user, "clear": [folder, *writes], "marker": marker})], 20)
            if done.returncode:
                logger.error("Couldn't clear up after a program: %s", done.stderr.decode("utf-8", "replace")[-300:])
    elif os.getuid() == 0:           # root keeps powers in there that can undo the protection
        raise SandboxError("Bench Lab runs as root")
    else:
        with tempfile.TemporaryDirectory(prefix="lb_root_") as root:
            job |= {"root": root, "read": sorted({*reads, sys.base_prefix}), "write": [folder, *writes]}
            p = run([*seal, json.dumps(job)], timeout, stdin, merge, stop=signal.SIGTERM)      # seal.py then ends all of it
    said = (p.stdout if merge else p.stderr).decode("utf-8", "replace")
    if p.returncode == 125 and said.startswith(marker):
        raise SandboxError(said.removeprefix(marker).strip())
    return p


@contextmanager
def workspace():
    """(an empty folder, the user its program runs as)."""
    user = _users.get() if _users else 0
    folder = tempfile.mkdtemp(prefix="lb_sbx_")
    try:
        yield folder, user
    finally:
        remove(folder)
        if _users:
            _users.put(user)


def remove(folder: str) -> None:
    """Whatever a program did to its folder: shut us out of parts of it, or nested them deeper than a path can be long."""
    if os.path.islink(folder):          # put in its place: nothing behind it is ours to touch
        os.unlink(folder)
        return
    with suppress(RecursionError):      # Python 3.12, when it's very deep
        shutil.rmtree(folder, ignore_errors=True)
    if os.path.lexists(folder):
        for cmd in (["chmod", "-R", "u+rwX"], ["rm", "-rf"]):
            subprocess.run([*cmd, "--", folder], stdin=subprocess.DEVNULL, capture_output=True, check=False)
    if os.path.lexists(folder):
        logger.error("Couldn't remove %s", folder)


def remove_leftovers() -> None:
    """Folders of a Bench Lab that was stopped too suddenly to clear up after itself. A day old, so nobody is using them."""
    for f in os.scandir(tempfile.gettempdir()):
        with suppress(OSError):
            about = f.stat(follow_symlinks=False)
            if (f.name.startswith(FOLDERS) and f.is_dir(follow_symlinks=False) and about.st_uid == os.getuid()
                    and time.time() - about.st_mtime > 86400):
                remove(f.path)


def ask_service(path: str, body: dict, timeout: float) -> dict:
    """Pass work on to the sandbox container."""
    try:
        with httpx.Client(transport=httpx.HTTPTransport(uds=SERVICE), timeout=timeout) as http:
            r = http.post(f"http://sandbox{path}", json=body)
            if r.status_code == 503:
                raise SandboxError(r.json()["detail"])
            r.raise_for_status()
            return r.json()
    except httpx.HTTPError as e:
        raise SandboxError(f"the sandbox container doesn't answer ({type(e).__name__})") from e


_works = False


def problem() -> str:
    """Why code can't be run safely on this computer; '' if it can."""
    global _works
    if _works:       # only good news is remembered: the sandbox container may still be starting
        return ""
    try:
        ok, out = run_tests("python", "print(40 + 2)")
        _works = ok and out.strip() == "42"
        return "" if _works else f"the test program failed: {out.strip()[-200:]}"
    except SandboxError as e:
        if SERVICE:
            return str(e)
        if os.getuid() == 0:
            return "programs can't be sealed off from root. Start Bench Lab from an ordinary account, or with Docker"
        return (f"this system doesn't let programs be sealed off ({e}). Run Bench Lab with Docker, or allow it: "
                "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0")


def run_tests(lang: str, program: str, timeout: float = 15, found: Found | None = None) -> tuple[bool, str]:
    """Build (if needed) and run a complete program with its tests: (all passed, the end of its output).
    `found` is the language to use, if not the one Bench Lab would choose."""
    if SERVICE:
        got = ask_service("/run", {"lang": lang, "program": program, "timeout": timeout}, timeout + 180)
        return got["ok"], got["output"]
    found = found or (Found({}, (), False) if lang == "python" else locate(lang))
    if not found:
        return False, f"{lang} isn't installed"
    with workspace() as (folder, user):
        Path(folder, _FILES[lang]).write_text(program)
        try:
            return _run(lang, found, folder, user, timeout)
        except subprocess.TimeoutExpired as e:
            return False, f"Timed out after {e.timeout:.0f}s"


def _run(lang: str, found: Found, folder: str, user: int, timeout: float) -> tuple[bool, str]:
    name, tools, env = _FILES[lang], found.programs, {"PATH": found.path}

    def step(cmd: list[str], secs: float, limits: dict, more_env: dict | None = None, **kw) -> tuple[bool, str]:
        p = sealed(cmd, folder, {**env, **(more_env or {})}, secs, limits, reads=found.folders, **{"user": user, **kw})
        return p.returncode == 0, p.stdout.decode("utf-8", "replace")[-2500:]

    normal = limits_for(60, 200, DATA=4 * _GB, NPROC=1024)
    if lang == "python":
        return step([os.path.realpath(sys.executable), "-s", "-P", "-B", "-u", name], timeout,
                    limits_for(30, 50, AS=2 * _GB, NPROC=1024), {"PYTHONHASHSEED": "0"})
    if lang == "js":
        return step([tools["node"], "--max-old-space-size=1024", name], timeout, normal)
    if lang == "elixir":
        return step([tools["elixir"], name], timeout, normal, {"ERL_FLAGS": "+S 2:2"})
    if lang == "rs":
        ok, out = step([tools["rustc"], "--edition", "2021", "-A", "warnings", *found.flags, "-o", "prog", name], 60, normal)
    else:
        cache = _go_cache()
        cache.mkdir(parents=True, exist_ok=True)
        Path(folder, "go.mod").write_text(f"module prog\n\ngo {_go_version(tools['go'])}\n")
        go = {"GOCACHE": str(cache), "GOPATH": f"{folder}/gopath", "GOPROXY": "off", "GOFLAGS": "-mod=mod",
              "GOTOOLCHAIN": "local", "CGO_ENABLED": "0"}
        with _building if user else nullcontext():
            ok, out = step([tools["go"], "test", "-vet=off", "-c", "-o", "prog", "."], 120, {**normal, "CPU": 300}, go,
                           writes=(str(cache),), user=_BUILDER if user else 0)
    if not ok:
        return False, "does not compile: " + out
    return step([f"{folder}/prog"], timeout, normal)
