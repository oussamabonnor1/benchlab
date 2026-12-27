"""Starts one program sealed off, then becomes it. Run by sandbox.py as `python -I -S seal.py <json>`; standard library only.

Two ways, depending on where Bench Lab runs:
  "root"  (plain Linux)  new user, mount, process and network namespaces. The program sees an empty disk with only the
          system folders and what it needs, read-only; its own work folder; no network; none of your processes or files.
  "uid"   (Docker)       the container is already sealed off (see compose.yaml), so the program only gets a user of its own.
"""
import contextlib
import ctypes
import errno
import json
import os
import platform
import resource
import shutil
import signal
import subprocess
import sys

NEWNS, NEWUTS, NEWIPC, NEWUSER, NEWPID, NEWNET = 0x20000, 0x4000000, 0x8000000, 0x10000000, 0x20000000, 0x40000000
MS_BIND, MS_REC, MS_PRIVATE, MS_NOSUID, MS_NODEV = 0x1000, 0x4000, 0x40000, 2, 4
RDONLY, NOSUID, NODEV = 1, 2, 4                      # mount_setattr flags
PR_SET_PDEATHSIG, PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP, SECCOMP_MODE_FILTER = 1, 38, 22, 2
SYS_mount_setattr, AT_RECURSIVE, MNT_DETACH = 442, 0x8000, 2
SYS_keyctl, KEYCTL_JOIN_SESSION_KEYRING = {"x86_64": 250}.get(platform.machine(), 219), 1
# What a program has no use for, but could look for holes in the system with: new namespaces, keys, tracing and the like.
# (Docker refuses these by itself.) The numbers differ per processor; on others than these two this extra lock is left out.
ARCH, CALLS = {
    "x86_64": (0xC000003E, {"socket": 41, "clone": 56, "refused": (248, 249, 250, 272, 298, 308, 321, 323, 425, 426, 427)}),
    "aarch64": (0xC00000B7, {"socket": 198, "clone": 220, "refused": (97, 217, 218, 219, 241, 268, 280, 282, 425, 426, 427)}),
}.get(platform.machine(), (0, {}))
CLONE3 = 435
SOCKETS = (1, 2, 10, 16)                             # unix, IPv4, IPv6, netlink. Not vsock, which leads from WSL to Windows
SYSTEM = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/etc/alternatives", "/etc/ld.so.cache", "/etc/ssl")
DEVICES = ("/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom")

libc = ctypes.CDLL(None, use_errno=True)


def check(result: int, what: str) -> None:
    if result < 0:
        err = ctypes.get_errno()
        raise OSError(err, f"{what}: {os.strerror(err)}")


def mount(src: str, dst: str, kind: str | None = None, flags: int = 0, data: str | None = None) -> None:
    enc = lambda s: s.encode() if s is not None else None  # noqa: E731
    check(libc.mount(enc(src), enc(dst), enc(kind), ctypes.c_ulong(flags), enc(data)), f"mount {dst}")


def lock_down(path: str, writable: bool) -> None:
    """Apply to the mount and everything mounted below it."""
    attr = (ctypes.c_uint64 * 4)(NOSUID | NODEV | (0 if writable else RDONLY), 0, 0, 0)
    check(libc.syscall(SYS_mount_setattr, -100, path.encode(), AT_RECURSIVE, attr, ctypes.sizeof(attr)), f"protect {path}")


def bind(src: str, root: str, writable: bool = False) -> None:
    dst = root + src
    if os.path.islink(src) and src in SYSTEM:        # /bin -> usr/bin and friends
        os.symlink(os.readlink(src), dst)
        return
    if os.path.isdir(src):
        os.makedirs(dst, exist_ok=True)
    else:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, "a").close()
    mount(src, dst, flags=MS_BIND | MS_REC)
    if src not in DEVICES:
        lock_down(dst, writable)


def namespaces(job: dict) -> None:
    """Build the empty disk and move into it. Ends in the child that will become the program."""
    uid, gid, root = os.getuid(), os.getgid(), job["root"]
    check(libc.unshare(NEWUSER | NEWNS | NEWPID | NEWNET | NEWIPC | NEWUTS), "new namespaces")
    # Mapped to the user's own id, not to root: the powers needed for the mounts below are lost when the program starts.
    for name, text in (("setgroups", "deny"), ("uid_map", f"{uid} {uid} 1"), ("gid_map", f"{gid} {gid} 1")):
        with open(f"/proc/self/{name}", "w") as f:
            f.write(text)
    libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL)     # Bench Lab stopping stops us, us stopping stops the program
    child = 0
    signal.signal(signal.SIGTERM, lambda *_: os.kill(child, signal.SIGKILL) if child else os._exit(1))      # out of time
    child = os.fork()
    if child:                                        # wait until all of it is gone, and pass on how it ended
        _, status = os.waitpid(child, 0)
        code = os.waitstatus_to_exitcode(status)
        os._exit(code if code >= 0 else 128 - code)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL)
    mount("none", "/", flags=MS_REC | MS_PRIVATE)
    mount("tmpfs", root, "tmpfs", MS_NOSUID | MS_NODEV, "size=64m,mode=755")
    for path in (*SYSTEM, *DEVICES, *job["read"]):
        if os.path.lexists(path):
            bind(path, root)
    for path in job["write"]:
        bind(path, root, writable=True)
    os.makedirs(root + "/proc", exist_ok=True)
    mount("proc", root + "/proc", "proc", MS_NOSUID | MS_NODEV)
    os.symlink("/proc/self/fd", root + "/dev/fd")
    os.makedirs(root + "/tmp", exist_ok=True)
    os.chdir(root)
    check(libc.pivot_root(b".", b"."), "pivot_root")
    check(libc.umount2(b".", MNT_DETACH), "leave the old disk")


class Rule(ctypes.Structure):
    _fields_ = [("code", ctypes.c_uint16), ("yes", ctypes.c_uint8), ("no", ctypes.c_uint8), ("k", ctypes.c_uint32)]


class Rules(ctypes.Structure):
    _fields_ = [("len", ctypes.c_uint16), ("rules", ctypes.POINTER(Rule))]


def fewer_system_calls() -> None:
    """A seccomp filter. Each rule says how many of the following ones to skip when it's true, and when it isn't."""
    if not ARCH:
        return
    load, equal, at_least, any_of, answer = 0x20, 0x15, 0x35, 0x45, 0x06
    allow, end, refuse, unknown = 0x7FFF0000, 0x80000000, 0x50000 | errno.EPERM, 0x50000 | errno.ENOSYS
    spaces = NEWNS | NEWUTS | NEWIPC | NEWUSER | NEWPID | NEWNET
    rules = [(load, 0, 0, 4), (equal, 1, 0, ARCH), (answer, 0, 0, end),            # another processor's numbers
             (load, 0, 0, 0), (at_least, 0, 1, 0x40000000), (answer, 0, 0, refuse)]
    for call in CALLS["refused"]:
        rules += [(equal, 0, 1, call), (answer, 0, 0, refuse)]
    rules += [(equal, 0, 1, CLONE3), (answer, 0, 0, unknown),                      # programs then use clone, which can be checked
              (equal, 0, 4, CALLS["clone"]), (load, 0, 0, 16), (any_of, 0, 1, spaces), (answer, 0, 0, refuse),
              (answer, 0, 0, allow),
              (equal, 0, len(SOCKETS) + 2, CALLS["socket"]), (load, 0, 0, 16),
              *((equal, len(SOCKETS) - i, 0, kind) for i, kind in enumerate(SOCKETS)), (answer, 0, 0, refuse),
              (answer, 0, 0, allow)]
    filled = (Rule * len(rules))(*(Rule(*r) for r in rules))
    check(libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(Rules(len(rules), filled)), 0, 0), "limit system calls")


def become(uid: int) -> None:
    os.setgroups([])
    os.setresgid(uid, uid, uid)
    os.setresuid(uid, uid, uid)


def clear(keep: list[str]) -> None:
    """End whatever this user still has running, and remove what it left outside the folders in `keep`."""
    try:
        os.kill(-1, signal.SIGKILL)                  # everything we may stop, except ourselves
    except ProcessLookupError:
        pass
    subprocess.run(["/usr/bin/ipcrm", "--all"], capture_output=True, check=False)       # shared memory; only its own can go
    for place in ("/tmp", "/dev/shm"):
        for f in os.scandir(place):
            try:
                if f.stat(follow_symlinks=False).st_uid == os.getuid() and f.path not in keep:
                    if not f.is_dir(follow_symlinks=False):
                        os.unlink(f.path)
                        continue
                    with contextlib.suppress(RecursionError):
                        shutil.rmtree(f.path, ignore_errors=True)
                    if os.path.lexists(f.path):      # shut, or nested deeper than a path can be long
                        for cmd in (["/bin/chmod", "-R", "u+rwX"], ["/bin/rm", "-rf"]):
                            subprocess.run([*cmd, "--", f.path], capture_output=True, check=False)
            except FileNotFoundError:                # another program's, gone meanwhile
                pass


def main() -> None:
    job = json.loads(sys.argv[1])
    try:
        if job.get("root"):
            namespaces(job)
        elif job.get("uid"):
            become(job["uid"])
            if job.get("clear"):
                clear(job["clear"])
                return
        os.chdir(job["cwd"])
        for name, value in job["limits"].items():
            resource.setrlimit(getattr(resource, "RLIMIT_" + name), (value, value))
        check(libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), "no new privileges")
        libc.syscall(SYS_keyctl, KEYCTL_JOIN_SESSION_KEYRING, None)      # an empty keyring instead of yours
        fewer_system_calls()
        os.execve(job["cmd"][0], job["cmd"], job["env"])
    except OSError as e:
        print(f"{job['marker']} {e}", file=sys.stderr)
        sys.exit(125)


main()
