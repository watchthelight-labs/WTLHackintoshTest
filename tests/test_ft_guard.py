#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tests/test_ft_guard.py | author: watchthelight </wtl>
# ft.guard_clear(): when does the result of a driver rollback guard belong to the boot that runs now.  bash tests/run.sh
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shim  # noqa: E402
import ft  # noqa: E402

BOOT = 1700000000
THIS = '6F1C0E52-4B7A-4D0E-9A35-2C81D7B0E4F6'
OTHER = 'A2B7D9C4-11E3-4F58-8C60-5D9E0F7A1B23'


def main():
    fails = []

    def expect(name, ok, shown=''):
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print('  ' + repr(shown))

    with tempfile.TemporaryDirectory() as tmp:
        os.environ['PATH'] = shim.tools(tmp, boot=BOOT) + os.pathsep + os.environ['PATH']
        guard = os.path.join(tmp, 'pending.json')

        def clear(session=THIS, **result):
            os.environ['BOOT_SESSION'] = session
            with open(guard, 'w') as fh:
                json.dump(result, fh)
            return ft.guard_clear()

        os.environ.pop('FT_GUARD_FILE', None)
        expect('no guard is set: clear', ft.guard_clear()[0])
        os.environ['FT_GUARD_FILE'] = guard
        expect('the guard file is gone: clear', ft.guard_clear()[0])
        for name, want, r in [
                ('a pass of this boot', True, clear(result='pass', started_boot=BOOT, started_session=THIS)),
                ('no result yet', False, clear(started_boot=BOOT, started_session=THIS)),
                ('a rollback', False, clear(result='rolled-back', started_boot=BOOT, started_session=THIS)),
                ('the clock was corrected by two hours, same boot id', True,
                 clear(result='pass', started_boot=BOOT - 7200, started_session=THIS)),
                ('the id of another boot, the same boot time', False,
                 clear(result='pass', started_boot=BOOT, started_session=OTHER)),
                ('a guard that records no id, one second off', True, clear(result='pass', started_boot=BOOT + 1)),
                ('a guard that records no id, 100 seconds off', False, clear(result='pass', started_boot=BOOT - 100)),
                ('a Mac that gives no id, one second off', True,
                 clear(session='', result='pass', started_boot=BOOT - 1, started_session=THIS)),
                ('a pass without a boot', False, clear(result='pass')),
                ('a boot time that is no number', False, clear(result='pass', started_boot='soon'))]:
            expect('%s: %s' % (name, 'clear' if want else 'not clear'), r[0] is want, r)
        os.environ['NO_BOOTTIME'] = '1'
        r = clear(session='', result='pass', started_boot=BOOT)
        expect('neither an id nor a boot time can be read: not clear', r[0] is False, r)
        r = clear(session='', result='pass')
        expect('no boot on either side: not clear', r[0] is False, r)
        os.environ.pop('NO_BOOTTIME')

    print('%d failed' % len(fails) if fails else 'all passed')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
