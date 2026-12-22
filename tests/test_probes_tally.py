#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tests/test_probes_tally.py | author: watchthelight </wtl>
# probes.tally(): a probe that prints no result line is not a pass.  bash tests/run.sh
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import probes as P  # noqa: E402


def main():
    fails = []

    def expect(name, got, want):
        ok = got == want
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print('  got  %r\n  want %r' % (got, want))

    t = P.tally(r'^ok ', r'^FAIL (\S+)', r'^refused ')
    expect('no output at all', t(0, '')[0], 'Fail')
    expect('the note says why', t(0, '')[2], 'no ok line in the output')
    expect('output in another format', t(0, 'result: 12 passed\n')[0], 'Fail')
    expect('only refused lines', t(0, 'refused a no\nrefused b no\n')[:2], ('Fail', '0 ok, 0 bad, 2 refused'))
    expect('only a failure', t(1, 'FAIL a broken\n')[0], 'Fail')
    expect('every line ok', t(0, 'ok a\nok b\n')[:2], ('Pass', '2 ok, 0 bad, 0 refused'))
    expect('ok lines and a refused one', t(0, 'ok a\nrefused b no\n')[0], 'Pass')
    expect('one bad line', t(0, 'ok a\nFAIL b broken\n'), ('Degraded', '1 ok, 1 bad, 0 refused', 'bad: b'))
    expect('a tally without refusals', P.tally(r'^ok ', r'^FAIL (\S+)')(0, 'ok a\n')[:2], ('Pass', '1 ok, 0 bad'))
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
