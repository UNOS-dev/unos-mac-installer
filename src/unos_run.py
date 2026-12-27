# SPDX-License-Identifier: MIT
"""One dry-run boundary for commands, Python file operations and the APFS ioctl."""
import os
import shlex
import stat
import subprocess
import sys
from subprocess import CalledProcessError, PIPE, STDOUT


class DryRunStop(SystemExit):
    pass


def changing(description):
    if os.environ.get("UNOS_DRY_RUN") == "1":
        print(f"Dry run. Would run {description}")
        print("Stopping here. The next step needs that change.")
        raise DryRunStop(0)


def read_only(args, stdin=None):
    match list(args):
        case ["diskutil", "mount", "readOnly", _]:
            return True
        case ["diskutil", "info", "-plist", _] | ["diskutil", "list", "-plist"]:
            return True
        case ["diskutil", "apfs", "list" | "listVolumeGroups", *rest]:
            return rest == ["-plist"] or (len(rest) == 2 and rest[-1] == "-plist")
        case ["diskutil", "apfs", "resizeContainer", _, "limits", "-plist"]:
            return True
        case ["ioreg", *_] | ["log", "show", *_] | ["sysctl", "-n", "kern.boottime"]:
            return True
        case ["nvram", "-p"] | ["bputil", "-d", "-v", _]:
            return True
        case ["scutil"]:
            return stdin == b"show State:/Users/ConsoleUser\n"
    return False


def check(args):
    public = args[:args.index("-p")] if args[0] == "bputil" and "-p" in args else args
    changing(shlex.join(public[:1] if args[0] == "aea" else public))


def run(args, **kwargs):
    if not read_only(args, kwargs.get("input")) or kwargs.get("shell") or "executable" in kwargs:
        check(args)
    return subprocess.run(args, **kwargs)


def popen(args, **kwargs):
    check(args)
    return subprocess.Popen(args, **kwargs)


def audit(event, args):
    # Includes pathlib, shutil and writes in the bundled firmware collectors.
    if event == "open":
        path, mode, flags = args
        # A read-only scutil query writes its question to a pipe on stdin.
        if isinstance(path, int) and stat.S_ISFIFO(os.fstat(path).st_mode):
            return
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            changing(f"write {path}")
    elif event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.chmod",
                   "os.chown", "os.chflags", "os.symlink", "os.link", "os.truncate",
                   "os.utime", "os.setxattr", "os.removexattr", "os.system"}:
        changing(f"{event} {args[0]}")
    elif event == "subprocess.Popen" and args[0] != "scutil":
        if not read_only(args[1]):
            check(args[1])


def protect_writes():
    if os.environ.get("UNOS_DRY_RUN") == "1":
        sys.dont_write_bytecode = True
        sys.addaudithook(audit)
