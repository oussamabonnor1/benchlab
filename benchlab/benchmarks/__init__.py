"""Importing this package registers every benchmark in core.REGISTRY, in this order: it's the order they're shown in."""
from . import (  # noqa: F401, I001
    procedural, trivia, code_tasks, datasets, established, ruler, languages, vision, threed)
