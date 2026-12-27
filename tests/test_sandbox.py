"""Model-written code must not reach the user's files, programs or network. These try to get out."""
import os
import platform
import time
from pathlib import Path

import pytest
from conftest import needs_sandbox

from benchlab import sandbox, toolchains
from benchlab.toolchains import HELLO

pytestmark = needs_sandbox


def python(code: str, timeout: float = 10) -> str:
    ok, out = sandbox.run_tests("python", code, timeout)
    assert ok, out
    return out.strip()


def test_result_and_output():
    assert sandbox.run_tests("python", "print('hi')") == (True, "hi\n")
    ok, out = sandbox.run_tests("python", "assert 1 == 2, 'nope'")
    assert not ok and "nope" in out


def test_files_of_the_user_are_not_there(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("key")
    places = [str(secret), __file__, "/etc/passwd", "/mnt", "/root"]
    assert python(f"import os; print([p for p in {places} if os.path.exists(p)])") == "[]"


def test_nothing_outside_its_folder_can_be_written():
    code = """
import os, sys
for d in ('/usr', '/usr/lib', sys.base_prefix, os.path.dirname(os.__file__)):
    try:
        open(d + '/planted', 'w')
        print('wrote to', d)
    except OSError:
        pass
os.system('mount -o remount,rw,bind /usr 2>/dev/null && echo remounted')
os.system('unshare -rm sh -c "mount -o remount,rw,bind /usr" 2>/dev/null && echo remounted')
"""
    assert python(code) == ""


def test_root_is_refused(monkeypatch):
    monkeypatch.setattr(sandbox.os, "getuid", lambda: 0)
    monkeypatch.setattr(sandbox, "_works", False)
    assert "ordinary account" in sandbox.problem()
    with pytest.raises(sandbox.SandboxError):
        sandbox.run_tests("python", "print(1)")


def test_no_network():
    code = """
import socket
for host, port in (('127.0.0.1', PORT), ('1.1.1.1', 53)):
    try:
        socket.create_connection((host, port), 2)
        print('reached', host)
    except OSError:
        pass
"""
    import socket
    with socket.create_server(("127.0.0.1", 0)) as listening:
        assert python(code.replace("PORT", str(listening.getsockname()[1]))) == ""


def test_other_programs_are_invisible_and_nothing_stays_behind():
    assert python("import os; print([p for p in os.listdir('/proc') if p.isdigit()])") == "['1']"
    ok, _ = sandbox.run_tests("python", "import subprocess; subprocess.Popen(['sleep', '98765'])")
    assert ok
    running = [p for p in Path("/proc").glob("[0-9]*/cmdline") if _read(p) == b"sleep\x0098765\x00"]
    assert not running


def _read(p: Path) -> bytes:
    try:
        return p.read_bytes()
    except OSError:
        return b""


def test_endless_programs_are_stopped():
    ok, out = sandbox.run_tests("python", "while True: pass", timeout=1)
    assert not ok and "Timed out" in out


def test_endless_output_is_cut_and_only_its_end_kept():
    ok, out = sandbox.run_tests("python", "import sys\nfor _ in range(400): print('x' * 100_000)\nsys.exit('the end')", 10)
    assert not ok and out.endswith("the end\n") and len(out) <= 2500


def test_a_program_left_running_does_not_keep_us_waiting():
    start = time.monotonic()
    ok, _ = sandbox.run_tests("python", "import subprocess; subprocess.Popen(['sleep', '30'], start_new_session=True)", 20)
    assert ok and time.monotonic() - start < 10


def test_python_orders_sets_the_same_way_every_time():
    assert python("print(hash('a'))") == python("print(hash('a'))")


def test_no_secrets_in_the_environment(monkeypatch):
    monkeypatch.setenv("UNSLOTH_API_KEY", "secret")
    assert "secret" not in python("import os; print(dict(os.environ))")
    assert os.environ["UNSLOTH_API_KEY"] == "secret"


@pytest.mark.toolchain
@pytest.mark.parametrize("lang", HELLO)
def test_languages(lang):
    if not toolchains.locate(lang):
        pytest.skip(f"{lang} isn't installed")
    ok, out = sandbox.run_tests(lang, HELLO[lang], 20)
    assert ok, out
    ok, out = sandbox.run_tests(lang, HELLO[lang].replace("2", "3"), 20)
    assert not ok


def test_locked_folders_are_removed_too(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox.tempfile, "tempdir", str(tmp_path))
    python("import os; os.makedirs('a/b'); open('a/b/c', 'w'); os.chmod('a/b', 0); os.chmod('a', 0)")
    assert not list(tmp_path.iterdir())


def test_folders_too_deep_for_a_path_are_removed_too(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox.tempfile, "tempdir", str(tmp_path))
    python("""
import os
for _ in range(1200):
    os.mkdir('d' * 200)
    os.chdir('d' * 200)
os.chmod('.', 0)
""")
    assert not list(tmp_path.iterdir())


def test_a_link_in_place_of_the_folder_leads_nowhere(tmp_path):
    (tmp_path / "photos").mkdir(mode=0o500)
    (tmp_path / "work").symlink_to(tmp_path / "photos")
    sandbox.remove(str(tmp_path / "work"))
    assert [p.name for p in tmp_path.iterdir()] == ["photos"] and (tmp_path / "photos").stat().st_mode & 0o777 == 0o500


def test_only_old_folders_of_our_own_are_cleared_up(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox.tempfile, "tempdir", str(tmp_path))
    for name in ("lb_sbx_old", "lb_3d_old", "lb_sbx_new", "photos"):
        (tmp_path / name / "sub").mkdir(parents=True)
        if name != "lb_sbx_new":
            os.utime(tmp_path / name, (time.time() - 2 * 86400,) * 2)
    (tmp_path / "lb_sbx_link").symlink_to(tmp_path / "photos")
    sandbox.remove_leftovers()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["lb_sbx_link", "lb_sbx_new", "photos"]


def test_a_program_cannot_pretend_that_sealing_failed():
    ok, out = sandbox.run_tests("python", "import sys; print('benchlab-sandbox: broken'); sys.exit(125)")
    assert not ok and "broken" in out


@pytest.mark.skipif(platform.machine() not in ("x86_64", "aarch64"), reason="no filter for this processor")
def test_no_way_around_through_the_system():
    code = """
import ctypes, os, socket, threading
libc = ctypes.CDLL(None, use_errno=True)
for name, kind in (('vsock', 40), ('alg', 38), ('packet', 17), ('bluetooth', 31)):
    try:
        socket.socket(kind, socket.SOCK_STREAM if kind == 40 else socket.SOCK_RAW if kind != 38 else socket.SOCK_SEQPACKET)
        print('opened', name)
    except OSError:
        pass
for flag in (0x10000000, 0x20000, 0x40000000):
    if libc.unshare(flag) == 0:
        print('new namespace')
if libc.syscall(425 , 8, ctypes.create_string_buffer(120)) >= 0:
    print('io_uring')
# what ordinary programs need still works
a, b = socket.socketpair(); a.send(b'x'); assert b.recv(1) == b'x'
t = threading.Thread(target=print, args=('threads',)); t.start(); t.join()
if os.fork() == 0: os._exit(0)
os.wait()
"""
    assert python(code) == "threads"
