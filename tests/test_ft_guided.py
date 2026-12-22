#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tests/test_ft_guided.py | author: watchthelight </wtl>
# ft.run_guided(): the cleanup command of a guided probe runs on every way out. The dialog, the screenshot and the
# probe list are replaced; the prep and cleanup commands run under bash.  bash tests/run.sh
import argparse
import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shim  # noqa: F401, E402
import ft  # noqa: E402


class Stop(Exception):
    pass


def main():
    fails = []

    def expect(name, ok, shown=''):
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print('  ' + repr(shown))

    ft.SHELL = '/bin/bash'
    with tempfile.TemporaryDirectory() as tmp:
        ft.REPO = Path(tmp)
        os.environ['FT_DATE'] = '2000-01-01'
        done = os.path.join(tmp, '2000-01-01', 'A', 'cleaned')
        probe = dict(id='x.g.one', area='x', feature='one', kind='guided', prompt='?', prep='touch $FT_OD/prepared',
                     cleanup='touch $FT_OD/cleaned', settle=0, needs=[], passes='AB')
        ft.P.PROBES = [probe]
        ft.subprocess.run = lambda *a, **k: None          # screencapture
        args = argparse.Namespace(pass_='A', area=None, only=None, auto=False)

        def attempt(answer):
            if os.path.exists(done):
                os.remove(done)
            ft.ask = answer
            try:
                ft.run_guided(args)
                return 'returned'
            except BaseException as e:
                return type(e).__name__

        def raise_(e):
            def f(*a):
                raise e
            return f

        expect('a normal answer runs the cleanup', attempt(lambda *a: ('Pass', '')) == 'returned' and os.path.exists(done))
        r = attempt(raise_(KeyboardInterrupt()))
        expect('Ctrl-C in the dialog still runs the cleanup', r == 'KeyboardInterrupt' and os.path.exists(done), r)
        r = attempt(raise_(Stop()))
        expect('an error in the dialog still runs the cleanup', r == 'Stop' and os.path.exists(done), r)
        probe['prep'] = 'touch $FT_OD/prepared; exit 1'
        expect('a failing prep still runs the cleanup', attempt(lambda *a: ('Pass', '')) == 'returned' and os.path.exists(done))
        probe['cleanup'] = ''
        expect('a probe without a cleanup is unchanged', attempt(lambda *a: ('Pass', '')) == 'returned' and not os.path.exists(done))
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
