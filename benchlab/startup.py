"""Puts the user's settings to use, for the web app and the command line alike."""
from __future__ import annotations

from . import benchmarks as _benchmarks  # noqa: F401  (registers the built-in benchmarks)
from . import effort, limits, profiles, userdata
from .config import Settings


def apply(s: Settings) -> list[str]:
    """Returns what was wrong with the user's own benchmarks, if anything."""
    profiles.apply_config(s.profiles)
    effort.apply_config(s.effort)
    limits.apply_config(s.limits)
    return userdata.load_custom()
