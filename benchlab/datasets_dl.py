"""Download-once, cache-forever helpers for public files, mostly benchmark datasets.

Files are fetched over HTTPS the first time something needs them; after that everything runs offline.
Datasets go to ``<data_dir>/datasets/<benchmark key>/``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)
_TIMEOUT = httpx.Timeout(connect=15, read=120, write=60, pool=60)
_checked: set[tuple[Path, str]] = set()     # files whose checksum was right, so each is read only once per start


stop: ContextVar[threading.Event | None] = ContextVar("stop", default=None)     # set by a run, so Pause ends its downloads


class DatasetDownloadError(RuntimeError):
    pass


def give_up_if_stopped() -> None:
    if (event := stop.get()) and event.is_set():
        raise DatasetDownloadError("the run was stopped")


def _is_right(path: Path, sha256: str | None) -> bool:
    if not path.exists() or not path.stat().st_size:
        return False
    if not sha256 or (path, sha256) in _checked:
        return True
    with open(path, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha256:
            return False
    _checked.add((path, sha256))
    return True


def download(url: str, dest: Path, sha256: str | None = None, log: Callable[[str], None] = logger.info) -> Path:
    """Fetch `url` to `dest` (atomic: temp file + rename). Does nothing if `dest` is there already.

    With `sha256`, a file with other contents is never kept: a download is refused, an older copy is fetched again.
    """
    dest = Path(dest)
    if _is_right(dest, sha256):
        return dest
    if dest.exists():
        logger.warning("%s isn't the expected file, fetching it again", dest)
    log(f"Downloading {dest.name}...")
    dest.parent.mkdir(parents=True, exist_ok=True)
    for left in dest.parent.glob("*.part"):         # by a program that was killed; one still growing is somebody's
        if time.time() - left.stat().st_mtime > 3600:
            left.unlink(missing_ok=True)
    fd, name = tempfile.mkstemp(prefix=dest.name + ".", suffix=".part", dir=dest.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f, httpx.stream("GET", url, follow_redirects=True, timeout=_TIMEOUT,
                                                    headers={"User-Agent": "benchlab"}) as r:
            if r.status_code != 200:
                raise DatasetDownloadError(f"Could not download {url} (HTTP {r.status_code}).")
            for chunk in r.iter_bytes(1 << 16):
                f.write(chunk)
                give_up_if_stopped()
        if not _is_right(tmp, sha256):
            raise DatasetDownloadError(f"{url} sent a different file than expected (wrong checksum), "
                                       "so it was thrown away.")
        tmp.replace(dest)
    except httpx.HTTPError as e:
        raise DatasetDownloadError(
            f"Could not download {url}: {type(e).__name__}: {e}. Files are fetched once, on first use, and kept in "
            f"{dest.parent}: connect to the internet (or copy the file there by hand) and try again.") from e
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def read_parquet(path: Path) -> list[dict]:
    import pyarrow.parquet as pq
    return pq.read_table(str(path)).to_pylist()


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data, indent: int | None = None) -> None:
    """All or nothing: a crash half way leaves the old file as it was."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=indent, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
