"""The languages model-written code needs, and the browser for the 3D tasks: found on this computer, or downloaded.

Downloads are fixed versions (the languages with known checksums, the browser by Playwright). They go to data/tools once and
never touch the rest of the system.
"""
from __future__ import annotations

import functools
import glob
import json
import logging
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from .config import TOOLS_DIR
from .datasets_dl import DatasetDownloadError, download, give_up_if_stopped

logger = logging.getLogger(__name__)
ARCH = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower(), "")
_RUST_ARCH = {"x64": "x86_64", "arm64": "aarch64"}.get(ARCH, "")
_DEB_ARCH = {"x64": "amd64", "arm64": "arm64"}.get(ARCH, "")
_lock = threading.Lock()


@dataclass(frozen=True)
class Tool:
    name: str
    version: str
    download_mb: int
    files: tuple[tuple[str, dict[str, str]], ...] = ()    # (address, {processor: sha256})


@dataclass(frozen=True)
class Found:
    """A language that's ready to use: its programs, the folders they need, and the PATH they expect."""
    programs: dict[str, str]
    folders: tuple[str, ...]
    downloaded: bool
    version: str = ""
    path: str = "/usr/bin:/bin"
    flags: tuple[str, ...] = field(default=())


_RUST = "https://static.rust-lang.org/dist/2026-11-27"
TOOLS = {
    "js": Tool("JavaScript", "24.24.0", 30, (
        (f"https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-{ARCH}.tar.xz",
         {"x64": "e18f625c59096773a08eabc889e41a9b44a265478ca3ad36441b66f8216dde17",
          "arm64": "1d72b6c0f94bed300f455af7a57c373b1b899cf6768c51176b336a200db5de31"}),)),
    "go": Tool("Go", "1.27.5", 71, (
        (f"https://go.dev/dl/go1.27.5.linux-{_DEB_ARCH}.tar.gz",
         {"x64": "174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91",
          "arm64": "6646f0fca41f88090aef3ebbfc2b93a80b33c329f16f8a140302809eea0ebbdb"}),)),
    # The musl version of Rust's library comes with everything needed to build a program, so no C compiler is required
    "rs": Tool("Rust", "1.100.1", 110, (
        (f"{_RUST}/rustc-1.100.1-{_RUST_ARCH}-unknown-linux-gnu.tar.xz",
         {"x64": "e8e8f0a79da23a7526aea34f2da59e96ea8f51e4ef5e5a3831f71f41e63a495e",
          "arm64": "1c195c642704e29d908f784e4df6b3fd90bc792f8ac8a1b222b1dfa36c8f9e40"}),
        (f"{_RUST}/rust-std-1.100.1-{_RUST_ARCH}-unknown-linux-musl.tar.xz",
         {"x64": "077a34ee391534782ff4b33e7d47f9517f694b92ae7c60e2a8526cce043da8ad",
          "arm64": "af15016b12ee0e63c54c6142c4dd141a6cdbd98cba2ccecbc1e1ab22eadc7353"}))),
    "elixir": Tool("Elixir", "1.20.5", 80, (
        (f"https://builds.hex.pm/builds/otp/{_DEB_ARCH}/ubuntu-22.04/OTP-29.2.1.tar.gz",
         {"x64": "b13ca3289953306d8e1969144502fa97e92c87c9d72b0d8401730206be7fcadb",
          "arm64": "49297eff8170789f7cfe803b897701cbf0b99de2d999ca743fde54c0a3ccb161"}),
        ("https://builds.hex.pm/builds/elixir/v1.20.5-otp-29.zip",
         dict.fromkeys(("x64", "arm64"), "f424d6f0bb710a1d4898f2645d8ad6cab3f5eab8d71848c0dda2579d3a8e8a06")))),
    "browser": Tool("3D browser", "", 100),
}


# ---------------------------------------------------------------- already on this computer

# A program sees the whole folder its language is in, so in your home folder only these are used: they hold nothing else.
# They also come before the PATH, where version managers put small stand-ins that don't work sealed off.
_MANAGERS = ("~/.nvm/versions/node/*", "~/.asdf/installs/{0}/*", "~/.local/share/mise/installs/{0}/*",
             "~/.rustup/toolchains/stable-*", "/snap/{0}/current", "/usr/local/{0}")

# Shows that a language works, sealed off and including what the tests use
HELLO = {
    "js": "require('node:assert').equal(1 + 1, 2)",
    "go": 'package prog\nimport "testing"\nfunc TestIt(t *testing.T) { if 1+1 != 2 { t.Fatal("no") } }',
    "rs": "fn main() { assert_eq!(1 + 1, 2); }",
    "elixir": 'ExUnit.start()\ndefmodule T do\n  use ExUnit.Case\n  test "it" do\n    assert 1 + 1 == 2\n  end\nend',
}


def _numbers(path: str) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", path)]


def _programs(name: str, manager_name: str = "") -> dict[str, str]:
    """{program: the folder it needs}, in the order to try them: from version managers (newest first), then from the PATH."""
    paths = [p for pattern in _MANAGERS
             for p in sorted(glob.glob(os.path.expanduser(f"{pattern.format(manager_name or name)}/bin/{name}")),
                             key=_numbers, reverse=True)]
    if (on_path := shutil.which(name)) and not Path(on_path).resolve().is_relative_to(Path.home()):
        paths.append(on_path)
    found = {}
    for path in paths:
        exe = Path(path).resolve()
        root = exe.parent.parent
        if exe.name == name and os.access(exe, os.X_OK) and (root == Path("/usr") or len(root.parts) > 2):
            found[str(exe)] = str(root)
    return found


def _candidates(lang: str) -> Iterator[Found]:
    def found(programs: dict[str, str], roots: set[str], **kw) -> Found:
        version = re.search(r"\d+\.\d+(\.\d+)?", next(iter(programs.values())))
        return Found(programs, tuple(sorted(roots - {"/usr"})), False, version.group(0) if version else "", **kw)

    if lang == "elixir":       # it works with the Erlang it was built for or a newer one, so try pairs
        for elixir, root in _programs("elixir").items():
            for erl, erl_root in _programs("erl", "erlang").items():
                yield found({"elixir": elixir}, {root, erl_root}, path=f"{Path(erl).parent}:{Path(elixir).parent}:/usr/bin:/bin")
    elif lang != "rs" or shutil.which("cc"):      # building Rust needs a C compiler; without one the download is used
        name = {"js": "node", "go": "go", "rs": "rustc"}[lang]
        for exe, root in _programs(name).items():
            yield found({name: exe}, {root})


def _complaint(lang: str, found: Found | None = None) -> str:
    """What goes wrong when the language is used sealed off; '' if it works."""
    from . import sandbox  # which needs this module itself
    try:
        ok, out = sandbox.run_tests(lang, HELLO[lang], 60, found)
    except sandbox.SandboxError as e:
        return str(e)
    return "" if ok else out.strip()[-300:] or "it doesn't start"


@functools.cache
def _installed(lang: str) -> Found | None:
    """The first one that works."""
    for found in _candidates(lang):
        if not (why := _complaint(lang, found)):
            return found
        logger.info("%s can't be used: %s", found.programs, why)
    return None


# ---------------------------------------------------------------- downloaded

def _folder(lang: str) -> Path:
    return TOOLS_DIR / f"{lang}-{TOOLS[lang].version}"


def _downloaded(lang: str) -> Found | None:
    d = _folder(lang)
    if not (d / "ready").exists():
        return None
    make = lambda programs, **kw: Found({k: str(d / v) for k, v in programs.items()}, (str(d),), True,  # noqa: E731
                                        TOOLS[lang].version, **kw)
    if lang == "js":
        return make({"node": "bin/node"})
    if lang == "go":
        return make({"go": "bin/go"})
    if lang == "rs":
        linker = d / "lib" / "rustlib" / f"{_RUST_ARCH}-unknown-linux-gnu" / "bin" / "rust-lld"
        return make({"rustc": "bin/rustc"}, flags=("--target", f"{_RUST_ARCH}-unknown-linux-musl", "-C", f"linker={linker}",
                                                   "-C", "linker-flavor=ld.lld", "-C", "link-self-contained=yes"))
    return make({"elixir": "bin/elixir"}, path=f"{d}/erlang/bin:{d}/bin:/usr/bin:/bin")


def _unpack(archive: Path, dest: Path, lang: str) -> None:
    """Unpack without the archive's top folder(s), and leave out documentation and other parts tests don't use."""
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            z.extractall(dest, [n for n in z.namelist() if n.startswith(("bin/", "lib/"))])
        for f in (dest / "bin").iterdir():
            f.chmod(0o755)
        return
    drop = 2 if lang == "rs" else 1        # rustc-1.x/rustc/bin/rustc, node-v24/bin/node
    if lang == "elixir":
        dest = dest / "erlang"
    with tarfile.open(archive) as t:
        keep = []
        for m in t:
            parts = Path(m.name).parts[drop:]
            if not parts or (lang == "js" and parts != ("bin", "node")) or (lang == "rs" and parts[0] not in ("bin", "lib")) \
                    or (lang == "go" and parts[0] in ("test", "doc", "api")):
                continue
            m.name = str(Path(*parts))
            if m.islnk():
                m.linkname = str(Path(*Path(m.linkname).parts[drop:]))
            keep.append(m)
        t.extractall(dest, keep, filter="data")
    if lang == "elixir":
        subprocess.run(["sh", "./Install", "-minimal", str(dest)], cwd=dest, check=True, capture_output=True)


def _fetch(lang: str) -> None:
    tool, dest = TOOLS[lang], _folder(lang)
    shutil.rmtree(dest, ignore_errors=True)      # what's left of an attempt that was cut off
    dest.mkdir(parents=True)
    for url, sums in tool.files:
        archive = download(url, TOOLS_DIR / "downloads" / url.rsplit("/", 1)[1], sha256=sums[ARCH])
        _unpack(archive, dest, lang)
        archive.unlink()
    (dest / "ready").touch()


# ---------------------------------------------------------------- the browser

def _browser_revision() -> str:
    import playwright
    listed = json.loads((Path(playwright.__file__).parent / "driver" / "package" / "browsers.json").read_text())["browsers"]
    return next(b["revision"] for b in listed if b["name"] == "chromium-headless-shell")


def browser_dir() -> Path | None:
    """Where Playwright's browser is, in the version this Playwright needs. None = not here yet."""
    name = f"chromium_headless_shell-{_browser_revision()}"
    places = (TOOLS_DIR / "browser", Path.home() / ".cache" / "ms-playwright")
    return next((d for d in places if (d / name / "INSTALLATION_COMPLETE").exists()), None)


def _fetch_browser() -> None:
    with subprocess.Popen([sys.executable, "-m", "playwright", "install", "chromium-headless-shell"], text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
                          env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": str(TOOLS_DIR / "browser")}) as p:
        try:
            output = None
            while output is None:
                try:
                    output, _ = p.communicate(timeout=0.5)
                except subprocess.TimeoutExpired:
                    give_up_if_stopped()
        except BaseException:
            os.killpg(p.pid, signal.SIGKILL)        # it downloads in a program of its own
            raise
    if p.returncode or not browser_dir():
        raise RuntimeError(output.strip()[-300:])


# ---------------------------------------------------------------- used by the rest of the app

_found: dict[str, Found] = {}


def locate(lang: str) -> Found | None:
    """The language if it's ready to use (nothing is downloaded)."""
    if lang not in _found and (found := _downloaded(lang) or _installed(lang)):
        _found[lang] = found
    return _found.get(lang)


def _ready(lang: str) -> bool:
    return bool(browser_dir() if lang == "browser" else locate(lang))


_tried: set[str] = set()


def ensure(lang: str, log: Callable[[str], None] = logger.info) -> None:
    """Make a language (or "browser") ready, downloading it the first time. RuntimeError says why it couldn't."""
    if lang == "python":
        return
    with _lock:
        _get(lang, log)
        # a download can be made for a newer system than this one, and then every answer would count as wrong
        if lang != "browser" and lang not in _tried:
            if why := _complaint(lang):
                raise RuntimeError(f"{TOOLS[lang].name} doesn't work on this computer: {why}")
            _tried.add(lang)


def _get(lang: str, log: Callable[[str], None]) -> None:
    if _ready(lang):
        return
    tool = TOOLS[lang]
    if not ARCH or not sys.platform.startswith("linux"):
        raise RuntimeError(f"{tool.name} isn't installed, and there is no download for this kind of computer")
    log(f"Downloading {tool.name} (about {tool.download_mb} MB, only this once)...")
    try:
        _fetch_browser() if lang == "browser" else _fetch(lang)
    except (OSError, RuntimeError, DatasetDownloadError, subprocess.CalledProcessError, tarfile.TarError) as e:
        raise RuntimeError(f"{tool.name} couldn't be downloaded: {e}") from e
    log(f"{tool.name} is ready")


def status() -> list[dict]:
    """What Settings shows for each language."""
    out = []
    for key, tool in TOOLS.items():
        if key == "browser":
            d = browser_dir()
            state, version = ("missing" if not d else "downloaded" if d.is_relative_to(TOOLS_DIR) else "installed"), ""
        else:
            found = locate(key)
            state = "missing" if not found else "downloaded" if found.downloaded else "installed"
            version = found.version if found else ""
        out.append({"key": key, "name": tool.name, "state": state, "version": version, "download_mb": tool.download_mb})
    return out
