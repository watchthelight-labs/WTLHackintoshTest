# <wtl> project: hackintosh-feature-test | file: tests/shim.py | author: watchthelight </wtl>
# Helpers for the tests: stand-ins for the macOS tools that a probe command calls, so that the real command line runs
# under bash on any Unix machine.
import os
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))


def exe(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as fh:
        fh.write('#!/bin/bash\n' + text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


def tools(root, boot=1700000000, ncpu=2):
    """a bin folder with sudo (it prints the password it was given to stderr and drops FT_PW like env_reset), sysctl, date -r, pgrep (a WindowServer), purge, dd (it makes the file and prints a rate, or hangs with DD_HANG), powermetrics (it hangs unless PM_FAST) and a
    process called yesterday.
    It is put in front of PATH by the caller."""
    b = os.path.join(root, 'bin')
    exe(os.path.join(b, 'sudo'), 'read -r pw; echo "sudo password: $pw" >&2; [ "$1" = -S ] && shift; '
        '[ "$1" = -p ] && shift 2; exec env -u FT_PW "$@"\n')
    exe(os.path.join(b, 'sysctl'), 'case "$2" in kern.boottime) [ -n "$NO_BOOTTIME" ] || echo "{ sec = %d, usec = 0 } Mon Nov 14 22:13:20 2023";; '
        'kern.bootsessionuuid) echo "$BOOT_SESSION";; hw.ncpu) echo %d;; esac\n' % (boot, ncpu))
    exe(os.path.join(b, 'date'), 'if [ "$1" = -r ]; then shift; e=$1; shift; exec /usr/bin/date -d "@$e" "$@"; fi; exec /usr/bin/date "$@"\n')
    exe(os.path.join(b, 'pgrep'), 'if [ "$2" = WindowServer ]; then echo 4242; else exec /usr/bin/pgrep "$@"; fi\n')
    exe(os.path.join(b, 'purge'), 'true\n')
    exe(os.path.join(b, 'powermetrics'), '[ -n "$PM_FAST" ] && { echo "CPU Power: 12 mW"; exit 0; }; sleep 31337\n')
    exe(os.path.join(b, 'dd'), 'for a in "$@"; do case $a in of=*) f=${a#of=};; esac; done; '
        '[ "$f" = /dev/null ] || : > "$f"; [ -n "$DD_HANG" ] && sleep 31337; '
        'echo "8589934592 bytes transferred in 1.000000 secs (2000000000 bytes/sec)"\n')
    exe(os.path.join(b, 'yesterday'), 'sleep "$@" & wait\n')    # a script: the process name is the file name
    return b
