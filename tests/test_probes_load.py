#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tests/test_probes_load.py | author: watchthelight </wtl>
# pwr.cpu and sto.speed leave nothing behind: the real command lines run under bash with powermetrics, dd, sudo and
# sysctl replaced. Run into a timeout they must end their load processes and delete the 4 GB file; run to the end they
# must not touch other processes.  bash tests/run.sh
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shim  # noqa: E402
import ft  # noqa: E402


def count(name):
    r = subprocess.run(['/usr/bin/pgrep', '-x', name], capture_output=True, text=True)
    return len(r.stdout.split())


def main():
    fails = []

    def expect(name, got, want):
        ok = got == want
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print('  got  %r\n  want %r' % (got, want))

    ft.SHELL = '/bin/bash'
    probes = {p['id']: p for p in ft.P.PROBES}
    stray = None
    with tempfile.TemporaryDirectory() as tmp:
        home = os.path.join(tmp, 'home')
        os.makedirs(home)
        os.environ['PATH'] = shim.tools(tmp, ncpu=3) + os.pathsep + os.environ['PATH']
        os.environ['HOME'] = home
        os.environ['FT_PW'] = 'hunter2'
        speed = os.path.join(home, '.ft-speed.bin')
        expect('no yes process before', count('yes'), 0)

        def run(pid, timeout, **env):
            os.environ.update(env)
            try:
                rc, out, dt = ft.sh(probes[pid]['cmd'], timeout=timeout, pw=True, od=tmp)
            finally:
                for k in env:
                    del os.environ[k]
            time.sleep(0.3)
            return rc, out, probes[pid]['check'](rc, out)

        stray = subprocess.Popen(['yesterday', '31340'], stdout=subprocess.DEVNULL)   # a name that contains "yes"
        rc, out, res = run('pwr.cpu', 60, PM_FAST='1')
        expect('pwr.cpu: Pass with the load stopped', (res[0], count('yes')), ('Pass', 0))
        expect('pwr.cpu: another process with yes in its name lives', stray.poll(), None)
        rc, out, res = run('pwr.cpu', 6)
        expect('pwr.cpu: a timeout leaves no yes behind', (rc, count('yes')), (124, 0))
        expect('pwr.cpu: the unrelated process still lives', stray.poll(), None)

        rc, out, res = run('sto.speed', 60)
        expect('sto.speed: both rates, file removed', (res[:2], os.path.exists(speed)), (('Pass', '2000 MB/s / 2000 MB/s'), False))
        rc, out, res = run('sto.speed', 2, DD_HANG='1')
        expect('sto.speed: a timeout removes the file', (rc, os.path.exists(speed)), (124, False))
    if stray:
        stray.kill()
        stray.wait()
    os.system('pkill -f "sleep 3133" 2>/dev/null')
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
