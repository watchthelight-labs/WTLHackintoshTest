#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tests/test_ft_sh.py | author: watchthelight </wtl>
# ft.sh(): what the shell may see (the sudo password only for SUDO commands). Runs the real commands under bash.  bash tests/run.sh
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shim  # noqa: E402
import ft  # noqa: E402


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
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
