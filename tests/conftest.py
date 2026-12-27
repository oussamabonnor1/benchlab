"""Every test run gets an empty Bench Lab folder of its own: your settings, results and benchmarks are never touched."""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

_home = tempfile.mkdtemp(prefix="benchlab-tests-")
atexit.register(shutil.rmtree, _home, ignore_errors=True)
for name in [n for n in os.environ if n.startswith("BENCHLAB_") or n == "UNSLOTH_API_KEY"]:
    del os.environ[name]
# Before anything imports benchlab.config. Downloaded languages and the browser are shared: they are the same
# for everyone, and only Go's compiled library is added to them.
os.environ["BENCHLAB_HOME"] = _home
os.environ["BENCHLAB_TOOLS"] = str(Path(__file__).parent.parent / "data" / "tools")

import pytest  # noqa: E402

from benchlab import sandbox, startup  # noqa: E402
from benchlab.config import BackendConfig, Settings  # noqa: E402

# In the automatic tests on GitHub nothing may be skipped: without the sandbox they fail
needs_sandbox = pytest.mark.skipif(bool(sandbox.problem()) and not os.environ.get("CI"), reason=sandbox.problem() or "works")


@pytest.fixture
def settings(tmp_path):
    s = Settings(backends=[BackendConfig("local", "openai", "http://127.0.0.1:9")], data_dir=tmp_path / "data",
                 db_path=tmp_path / "benchlab.sqlite")
    startup.apply(s)
    return s


def cannot_test(why: str):
    """Skips a test that needs something this computer doesn't have. On GitHub it was downloaded first, so there it fails."""
    (pytest.fail if os.environ.get("CI") else pytest.skip)(why)
