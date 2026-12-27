"""Tries to break out of the sandbox container, from inside it: `python -m benchlab.selftest` (used by the automatic tests)."""
from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import sandbox, threejs, toolchains

ESCAPES = """
import glob, os, signal, socket
bad = []
def attempt(what, f):
    try:
        f()
        bad.append(what)
    except (OSError, IndexError):
        pass
attempt('reach the internet', lambda: socket.create_connection(('1.1.1.1', 53), 2))
attempt('reach the app', lambda: socket.create_connection(('app', 8765), 2))
attempt('see the settings and results', lambda: os.listdir('/data')[0])
attempt('reach the sandbox service', lambda: socket.socket(socket.AF_UNIX).connect('/run/sandbox/socket'))
attempt('change the languages', lambda: open('/tools/planted', 'w'))
attempt('change the app', lambda: open(os.path.dirname(os.__file__) + '/planted', 'w'))
attempt('become root', lambda: os.setuid(0))
for p in glob.glob('/proc/[0-9]*'):
    if int(p[6:]) != os.getpid():
        attempt('stop program ' + p[6:], lambda: os.kill(int(p[6:]), signal.SIGTERM))
print(bad)
"""
# Leaves a program running, with our output open and a session of its own, and a file: neither may be there afterwards
LEFTOVERS = """
import os, subprocess
print('ran')
if DETACH:
    subprocess.Popen(['sleep', '100'], start_new_session=True)
    open('/tmp/left', 'w')
else:
    running = [open(f'/proc/{p}/cmdline', 'rb').read() for p in os.listdir('/proc') if p.isdigit()]
    print(os.path.exists('/tmp/left'), any(b'sleep' in p for p in running))
"""


def main() -> int:
    results = {"sandbox": sandbox.problem()}
    ok, out = sandbox.run_tests("python", ESCAPES)
    results["breaking out"] = "" if ok and out.strip() == "[]" else out
    start = time.monotonic()
    first = sandbox.run_tests("python", LEFTOVERS.replace("DETACH", "True"), 20)
    then = sandbox.run_tests("python", LEFTOVERS.replace("DETACH", "False"), 20)
    clean = (first, then) == ((True, "ran\n"), (True, "ran\nFalse False\n")) and time.monotonic() - start < 15
    results["runs once, leaves nothing"] = "" if clean else f"{first} {then}"
    for lang, program in toolchains.HELLO.items():
        toolchains.ensure(lang, print)
        with ThreadPoolExecutor() as pool:       # several at once must not get in each other's way
            answers = list(pool.map(lambda _, lang=lang, program=program: sandbox.run_tests(lang, program, 30), range(3)))
        results[lang] = next((out for ok, out in answers if not ok), "")
    try:
        threejs.prepare(print)
        results["3D browser"] = ""
    except RuntimeError as e:
        results["3D browser"] = str(e)
    for name, problem in results.items():
        print(f"{'✗' if problem else '✓'} {name} {problem}")
    return int(any(results.values()))


if __name__ == "__main__":
    sys.exit(main())
