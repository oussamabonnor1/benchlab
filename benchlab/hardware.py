"""What a model server's computer is made of, so a run's speed can be read next to the hardware it was measured on."""
from __future__ import annotations

import functools
import logging
import os
import platform
import re
import socket
import subprocess
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from .config import MODEL_HOST, BackendConfig

logger = logging.getLogger(__name__)
FIELDS = ("gpu", "gpu_memory_gb", "cpu", "ram_gb", "os", "label")
_NUMBERS = ("gpu_memory_gb", "ram_gb")


def _nvidia(*fields: str) -> list[list[str]]:
    """One row per NVIDIA graphics card; [] if there is none or its driver isn't visible from here."""
    try:
        p = subprocess.run(["nvidia-smi", f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [[x.strip() for x in line.split(",")] for line in p.stdout.splitlines() if line.strip()] if p.returncode == 0 else []


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:       # "[N/A]"
        return 0.0


def _read(path: str) -> str:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def _amd() -> tuple[str, float]:
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*/device/mem_info_vram_total")):
        name = _read(str(card.with_name("product_name"))).strip()
        return name or "AMD graphics card", _number(_read(str(card))) / 1024**3
    return "", 0.0


def _system() -> str:
    release = platform.release().lower()
    in_docker = os.path.exists("/.dockerenv")
    if "microsoft" in release:
        return "Windows (Docker)" if in_docker else "Windows (WSL)"
    if "linuxkit" in release:
        return "macOS (Docker)"
    name = re.search(r'^PRETTY_NAME="?([^"\n]+)', _read("/etc/os-release"), re.M)
    return "Linux (Docker)" if in_docker else name.group(1) if name else platform.system()


@functools.lru_cache(maxsize=1)
def detect() -> dict:
    """Only what could be found. In Docker or WSL, memory is what the virtual machine was given, not what is installed."""
    cards = _nvidia("name", "memory.total")
    if cards:
        names = Counter(name for name, _ in cards)
        gpu = " + ".join(f"{n} × {name}" if n > 1 else name for name, n in names.items())
        gpu_gb = sum(_number(memory) for _, memory in cards) / 1024
    else:
        gpu, gpu_gb = _amd()
    cpu = re.search(r"^model name\s*:\s*(.+)$", _read("/proc/cpuinfo"), re.M)
    ram = re.search(r"^MemTotal:\s*(\d+)", _read("/proc/meminfo"), re.M)
    found = {"gpu": gpu, "gpu_memory_gb": round(gpu_gb), "cpu": cpu.group(1).strip() if cpu else platform.processor(),
             "ram_gb": round(int(ram.group(1)) / 1024**2) if ram else 0, "os": _system()}
    return {k: v for k, v in found.items() if v}


def clean(custom: dict) -> dict:
    """The user's corrections, checked. Raises ValueError with a message for them."""
    out = {}
    for k in FIELDS:
        v = custom.get(k)
        if v in (None, ""):
            continue
        if k in _NUMBERS:
            try:
                v = round(float(v), 1)
            except (TypeError, ValueError):
                raise ValueError("Memory must be a number of GB.") from None
            if not 0 < v < 100_000:
                raise ValueError("Memory must be a number of GB.")
            out[k] = int(v) if v == int(v) else v
        else:
            out[k] = str(v).strip()[:120]
    return out


def current(custom: dict) -> dict:
    return {**detect(), **custom}


def is_here(url: str) -> bool:
    """Whether a model server runs on this computer, going by its address."""
    host = (urlsplit(url).hostname or "").lower()
    if host in ("localhost", MODEL_HOST, socket.gethostname().lower()) or host.startswith("127."):
        return True
    if not re.fullmatch(r"[\d.]+|[\da-f:]+", host):
        return False
    try:       # only an address of our own can be listened on
        with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as s:
            s.bind((host, 0))
            return True
    except OSError:
        return False


def of_server(server: BackendConfig, custom: dict) -> dict:
    """This computer, or what the user said about the other one: we can't look inside that, so at least it has a name."""
    if is_here(server.base_url):
        return {**current(custom), **server.hardware}
    return server.hardware or {"label": urlsplit(server.base_url).hostname}


def short(hw: dict | None) -> str:
    """"RTX 4060 Ti 8 GB · Ryzen 9 5950X · 64 GB", for exports and the command line (the page has its own copy in JS)."""
    if not hw:
        return ""
    tidy = lambda s: re.sub(r"\s+", " ", re.sub(  # noqa: E731
        r"NVIDIA|GeForce|AMD|Intel|Core\(TM\)|\((R|TM)\)|\d+-Core|Processor|CPU|@.*", " ", s or "")).strip()
    gpu = tidy(hw.get("gpu")) + (f" {hw['gpu_memory_gb']} GB" if hw.get("gpu_memory_gb") else "")
    return " · ".join(x for x in (gpu.strip(), tidy(hw.get("cpu")), f"{hw['ram_gb']} GB" if hw.get("ram_gb") else "") if x)


class GpuSampler:
    """Notes the graphics cards' memory, load and power every few seconds while a model answers (NVIDIA only, and not when
    the model runs on another computer).

    with GpuSampler(here=True) as gpu: ...; gpu.summary()"""

    def __init__(self, here: bool, interval: float = 2.0):
        self.here, self.interval = here, interval
        self.samples: list[tuple[float, ...]] = []       # memory in use (MB), load (%), power (W)
        self._started = self._ended = 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)

    def _watch(self) -> None:
        failed = 0
        while failed < 5:       # one that fails is skipped; without an NVIDIA card they all do
            if cards := _nvidia("memory.used", "utilization.gpu", "power.draw"):
                memory, load, power = zip(*(map(_number, card) for card in cards), strict=True)
                self.samples.append((sum(memory), sum(load) / len(load), sum(power)))
            failed = 0 if cards else failed + 1
            if self._stop.wait(self.interval):
                return

    def __enter__(self) -> GpuSampler:
        self._started = time.monotonic()
        if self.here:
            self._thread.start()
        return self

    def __exit__(self, *_) -> None:
        self._stop.set()
        self._ended = time.monotonic()
        if self.here:
            self._thread.join(timeout=15)

    def summary(self) -> dict:
        if not self.samples:
            return {}
        memory, load, power = zip(*list(self.samples), strict=True)
        hours = ((self._ended or time.monotonic()) - self._started) / 3600
        return {"gpu_name": detect().get("gpu", ""), "gpu_total_mb": 1024 * detect().get("gpu_memory_gb", 0),
                "gpu_peak_mem_mb": max(memory),
                "gpu_avg_util": round(sum(load) / len(load), 1), "gpu_avg_power_w": round(sum(power) / len(power), 1),
                "gpu_energy_wh": round(sum(power) / len(power) * hours, 2)}
