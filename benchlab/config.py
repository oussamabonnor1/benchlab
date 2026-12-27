"""Settings: where the servers are, API keys, where data lives.

Everything Bench Lab writes lives under HOME: benchlab.toml, results/, custom/ and data/ (downloads).
Later wins: built-in defaults, benchlab.toml, environment variables. Values from the environment are used, never saved.
"""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

_CHECKOUT = Path(__file__).resolve().parent.parent


def _home() -> Path:
    if os.environ.get("BENCHLAB_HOME"):
        return Path(os.environ["BENCHLAB_HOME"]).expanduser().resolve()
    if (_CHECKOUT / "pyproject.toml").exists():
        return _CHECKOUT
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "benchlab"


HOME = _home()
CONFIG_PATH = Path(os.environ.get("BENCHLAB_CONFIG") or HOME / "benchlab.toml")
TOOLS_DIR = Path(os.environ.get("BENCHLAB_TOOLS") or HOME / "data" / "tools")  # downloaded languages, browser, three.js
# Where the model servers are, seen from here. Inside Docker "localhost" is the container, so compose.yaml sets this.
MODEL_HOST = os.environ.get("BENCHLAB_MODEL_HOST") or "127.0.0.1"


@dataclass
class BackendConfig:
    name: str
    kind: str  # "unsloth" | "ollama" | "openai"
    base_url: str
    api_key: str = ""
    enabled: bool = True
    load_context: int = 0    # Unsloth only: context length to request when loading a model (0 = let Studio decide)
    load_timeout: int = 600  # Unsloth only: give up on a model load after this many seconds
    hardware: dict = field(default_factory=dict)  # the computer it runs on, if Bench Lab can't tell (see hardware.py)
    env_key: bool = True     # False: its key was changed in the app, or it moved, so a key in the environment isn't for it


@dataclass
class Settings:
    backends: list[BackendConfig] = field(default_factory=list)
    data_dir: Path = HOME / "data"
    db_path: Path = HOME / "results" / "benchlab.sqlite"
    host: str = "127.0.0.1"
    port: int = 8765
    allowed_hosts: list[str] = field(default_factory=list)  # extra names this app may be opened under (e.g. "my-pc.lan")
    profiles: dict = field(default_factory=dict)       # [profiles.*] tables: custom profiles / built-in overrides
    effort: dict = field(default_factory=dict)         # [effort] low / medium / high: thinking-token caps
    hardware: dict = field(default_factory=dict)       # [hardware] corrections to what was detected (see hardware.py)
    limits: dict = field(default_factory=dict)         # [limits] what counts as good (see limits.py)
    saved_general: dict = field(default_factory=dict)  # [general] as written in the file, so saving keeps it as it was
    from_env: dict = field(default_factory=dict)       # {server name: {field: (value from the environment, file's value)}}

    def backend(self, name: str) -> BackendConfig:
        for b in self.backends:
            if b.name == name:
                return b
        raise KeyError(f"No backend named {name!r}. Known: {[b.name for b in self.backends]}")


def _env_prefix(b: BackendConfig) -> str:
    return f"BENCHLAB_{b.name.upper().replace('-', '_')}_"


def forget_env_key(s: Settings, b: BackendConfig) -> None:
    """The app decides about this server's key from now on. The one in the environment is still there at the next start,
    and would otherwise come back, for whatever address the server has by then."""
    s.from_env.get(b.name, {}).pop("api_key", None)
    if os.environ.get(_env_prefix(b) + "API_KEY") or (b.kind == "unsloth" and os.environ.get("UNSLOTH_API_KEY")):
        b.env_key = False


def _env_overrides(b: BackendConfig) -> dict:
    prefix = _env_prefix(b)
    found = {}
    if url := os.environ.get(prefix + "URL"):
        found["base_url"] = clean_url(url, b.kind)
    if not b.env_key and not url:       # with an address of its own in the environment, the two belong together
        return found
    key = os.environ.get(prefix + "API_KEY")
    if not key and b.kind == "unsloth" and not b.api_key:
        from .hardware import is_here  # the key names no server, so it only goes to the one on this computer
        key = os.environ.get("UNSLOTH_API_KEY") if is_here(found.get("base_url", b.base_url)) else ""
    if key:
        found["api_key"] = clean_key(key)
    return found


def clean_key(key: str) -> str:
    """Without the space or line ending that easily comes along: with it, the key would show up in error messages."""
    return "".join(str(key).split())


def clean_url(url: str, kind: str) -> str:
    """Most tools show their OpenAI-style address with /v1, which Bench Lab adds itself."""
    url = url.strip().rstrip("/")
    return url.removesuffix("/v1") if kind == "openai" else url


def _take_over_old_files() -> None:
    """Until December 2026 this app was called localbench. Its settings and results are used under their new names."""
    for new in (CONFIG_PATH, *(HOME / "results" / f"benchlab.sqlite{part}" for part in ("-journal", "-wal", "-shm", ""))):
        old = new.with_name(new.name.replace("benchlab", "localbench"))
        if old != new and old.exists() and not new.exists():
            old.rename(new)


def load_settings() -> Settings:
    _take_over_old_files()
    raw = {}
    if CONFIG_PATH.exists():
        with contextlib.suppress(OSError):      # it holds API keys, and may have been copied from the example by hand
            CONFIG_PATH.chmod(0o600)
        raw = tomllib.loads(CONFIG_PATH.read_text())
    general = raw.get("general") or {}
    s = Settings(
        backends=[BackendConfig(name, b.get("kind", "openai"), clean_url(b.get("base_url", ""), b.get("kind", "openai")),
                                clean_key(b.get("api_key", "")),
                                b.get("enabled", True), int(b.get("load_context", 0)), int(b.get("load_timeout", 600)),
                                dict(b.get("hardware") or {}), b.get("env_key", True))
                  for name, b in (raw.get("backends") or {}).items()] or
                 [BackendConfig("unsloth", "unsloth", f"http://{MODEL_HOST}:8888"),
                  BackendConfig("ollama", "ollama", f"http://{MODEL_HOST}:11434")],
        profiles=dict(raw.get("profiles") or {}), effort=dict(raw.get("effort") or {}),
        hardware=dict(raw.get("hardware") or {}), limits=dict(raw.get("limits") or {}), saved_general=dict(general),
        allowed_hosts=[str(x) for x in general.get("allowed_hosts") or []],
    )
    if general.get("data_dir"):
        s.data_dir = Path(general["data_dir"]).expanduser()
    if general.get("db_path"):
        s.db_path = Path(general["db_path"]).expanduser()
    s.host = os.environ.get("BENCHLAB_HOST") or general.get("host", s.host)
    s.port = int(general.get("port", s.port))
    for b in s.backends:
        if found := _env_overrides(b):
            s.from_env[b.name] = {k: (v, getattr(b, k)) for k, v in found.items()}
            for k, v in found.items():
                setattr(b, k, v)
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    return s


def _toml(v) -> str:
    if isinstance(v, dict):
        return "{" + ", ".join(f"{_toml(str(k))} = {_toml(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(map(_toml, v)) + "]"
    if isinstance(v, (bool, int, float)):
        return json.dumps(v)
    return json.dumps(str(v), ensure_ascii=False).replace("\x7f", "\\u007f")   # a JSON string is a valid TOML string


def _table(name: str, values: dict) -> list[str]:
    return [f"[{name}]", *(f"{_toml(str(k))} = {_toml(v)}" for k, v in values.items()), ""]


def _as_saved(s: Settings, b: BackendConfig) -> BackendConfig:
    """The server as the file should hold it: a value still equal to the environment's goes back to the file's own."""
    return replace(b, **{k: mine for k, (env, mine) in s.from_env.get(b.name, {}).items() if getattr(b, k) == env})


def save_settings(s: Settings) -> None:
    """Write benchlab.toml in one step, readable only by you: it holds API keys."""
    general = {**s.saved_general, "allowed_hosts": s.allowed_hosts}
    lines = ["# Bench Lab settings (written by the app; safe to edit by hand)", "",
             *_table("general", {k: v for k, v in general.items() if v not in ([], None)})]
    if s.effort:
        lines += _table("effort", s.effort)
    if s.hardware:
        lines += _table("hardware", s.hardware)
    if s.limits:
        lines += _table("limits", s.limits)
    for b in s.backends:
        lines += _table(f"backends.{_toml(b.name)}", {k: v for k, v in vars(_as_saved(s, b)).items()
                                                         if k != "name" and v != {} and (k, v) != ("env_key", True)})
    for key, p in s.profiles.items():
        lines += _table(f"profiles.{_toml(key)}", p)
    text = "\n".join(lines)
    tomllib.loads(text)      # never replace a good file with one that can't be read back
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=CONFIG_PATH.parent, prefix=".benchlab-")   # mkstemp files are private (0600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, CONFIG_PATH)
    except BaseException:
        os.unlink(tmp)
        raise
