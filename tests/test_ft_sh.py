#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tests/test_ft_sh.py | author: watchthelight </wtl>
# ft.sh(): what the shell may see (the sudo password only for SUDO commands) and what is left behind when a command
# runs into its timeout. Runs the real commands under bash.  bash tests/run.sh
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shim  # noqa: E402
import ft  # noqa: E402


def alive(marker):
    return subprocess.run(['pgrep', '-f', marker], capture_output=True).returncode == 0


def main():
    fails = []

    def expect(name, ok, shown=''):
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print('  ' + repr(shown))

    ft.SHELL = '/bin/bash'
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['PATH'] = shim.tools(tmp) + os.pathsep + os.environ['PATH']
        os.environ['FT_PW'] = 'hunter2'

        rc, out, _ = ft.sh('env | grep ^FT_PW= ; echo done')
        expect('a command without SUDO does not get the password', rc == 0 and 'hunter2' not in out and 'FT_PW' not in out, out)
        rc, out, _ = ft.sh('SUDO env | grep -c ^FT_PW=; echo done', pw=True)
        expect('a SUDO command still gets it from the environment', 'sudo password: hunter2' in out and out.count('done') == 1, out)
        rc, out, _ = ft.sh('echo "[$FT_REPO] [$FT_OD]"', od=tmp)
        expect('the other variables are still set', '[%s] [%s]' % (ft.REPO, tmp) in out, out)
        rc, out, _ = ft.sh('echo out; echo err >&2; exit 3')
        expect('output and exit status of a normal command', rc == 3 and out.startswith('out') and '[stderr]\nerr' in out, (rc, out))

        t0 = time.time()
        rc, out, _ = ft.sh('(sleep 31338 &); (sleep 31338 &); echo started; sleep 31338', timeout=1)
        time.sleep(0.3)
        expect('a timeout ends the shell and what it started', rc == 124 and 'started' in out and '[timeout after 1s]' in out
               and not alive('sleep 31338') and time.time() - t0 < 10, (rc, out, alive('sleep 31338')))
        rc, out, _ = ft.sh('trap "echo cleaned" TERM; sleep 31339 & wait', timeout=1)
        expect('the shell gets TERM first and can clean up', rc == 124 and 'cleaned' in out and not alive('sleep 31339'), (rc, out))
        # a process of the group that belongs to root (powermetrics started with sudo) refuses the final KILL
        real_killpg = os.killpg

        def refuse_kill(pgid, sig):
            try:
                real_killpg(pgid, sig)
            except ProcessLookupError:
                pass
            if sig == 9:
                raise PermissionError(1, 'Operation not permitted')
        os.killpg = refuse_kill
        try:
            rc, out, _ = ft.sh('sleep 31340', timeout=1)
        except PermissionError as e:
            rc, out = 'PermissionError', str(e)
        finally:
            os.killpg = real_killpg
        expect('a root process in the group does not abort the run', rc == 124 and '[timeout after 1s]' in out, (rc, out))
    os.system('pkill -f "sleep 3133" 2>/dev/null')
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
