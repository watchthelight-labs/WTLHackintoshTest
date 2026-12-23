#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tests/test_probes_files.py | author: watchthelight </wtl>
# The probes that look for report files (panics, corecapture, crashes, end of pass): the real command runs under bash
# against folders that this file fills, with sysctl and date -r replaced. A probe that cannot fail is worse than none,
# so every probe gets a case that must fail and one that must stay quiet.  bash tests/run.sh
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shim  # noqa: E402
import ft  # noqa: E402

BOOT = time.time() - 3600           # the machine booted an hour ago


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
    with tempfile.TemporaryDirectory() as tmp:
        sysrep, home, od = (os.path.join(tmp, x) for x in ('sysrep', 'home', 'od'))
        userrep = os.path.join(home, 'Library', 'Logs', 'DiagnosticReports')
        os.makedirs(sysrep)
        os.makedirs(od)
        os.environ['PATH'] = shim.tools(tmp, boot=int(BOOT)) + os.pathsep + os.environ['PATH']
        os.environ['HOME'] = home
        open(os.path.join(od, '.ws_pid'), 'w').write('4242\n')
        open(os.path.join(od, '.t0'), 'w').write('%d\n' % int(BOOT))

        def put(folder, name, text='', age=0):
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, name)
            open(path, 'w').write(text)
            t = time.time() - age
            os.utime(path, (t, t))

        def clear():
            for d in (sysrep, userrep):
                if os.path.isdir(d):
                    for f in os.listdir(d):
                        os.remove(os.path.join(d, f))

        def run(pid):
            p = probes[pid]
            cmd = p['cmd'].replace('$HOME/Library/Logs/DiagnosticReports', '@user').replace('/Library/Logs/DiagnosticReports', sysrep)
            rc, out, _ = ft.sh(cmd.replace('@user', userrep), od=od)
            return p['check'](rc, out)[:2]

        clear()
        expect('panics: none', run('plat.panics'), ('Pass', '0 panic reports'))
        put(sysrep, 'Kernel-2026-10-31-055832.panic', 'panic', age=60)
        expect('panics: a Kernel-<date>.panic after the boot', run('plat.panics'), ('Fail', '1 panic reports'))
        clear()
        put(sysrep, 'panic-full-2026-10-31-055832.0002.ips', 'panic', age=60)
        put(sysrep, 'Kernel-2026-10-30-055832.panic', 'panic', age=60)
        expect('panics: both spellings are counted, one line each', run('plat.panics'), ('Fail', '2 panic reports'))
        clear()
        put(sysrep, 'Kernel-2026-01-01-000000.panic', 'panic', age=86400)
        put(sysrep, 'Safari_2026-10-31-055832_host.ips', 'crash', age=60)
        expect('panics: an old panic and another report are quiet', run('plat.panics'), ('Pass', '0 panic reports'))
        os.rmdir(sysrep) if not os.listdir(sysrep) else clear() or os.rmdir(sysrep)
        expect('panics: a find that fails is an Error', run('plat.panics')[0], 'Error')
        os.makedirs(sysrep)
        os.environ['NO_BOOTTIME'] = '1'
        for pid in ('plat.panics', 'plat.corecapture', 'plat.crashes'):
            expect(pid + ': no boot time is an Error', run(pid)[0], 'Error')
        del os.environ['NO_BOOTTIME']

        expect('corecapture: none', run('plat.corecapture'), ('Pass', '0 this boot'))
        put(sysrep, 'Kernel-2026-10-31-055832.panic', 'panicked in corecapture::start', age=60)
        put(sysrep, 'Kernel-2026-10-31-065832.panic', 'panicked in IOGraphics', age=60)
        expect('corecapture: only the report that names it', run('plat.corecapture'), ('Fail', '1 this boot'))
        clear()
        put(sysrep, 'Kernel-2026-01-01-000000.panic', 'corecapture', age=86400)
        expect('corecapture: an old report is quiet', run('plat.corecapture'), ('Pass', '0 this boot'))
        clear()
        put(sysrep, 'Kernel-2026-10-31-065832.panic', 'panicked in IOGraphics', age=60)
        expect('corecapture: a panic without the word is quiet', run('plat.corecapture'), ('Pass', '0 this boot'))

        clear()
        expect('crashes: none, and no user folder yet', run('plat.crashes'), ('Pass', '0 reports'))
        put(userrep, 'Safari-2026-10-31-055832.ips', 'crash', age=60)
        put(sysrep, 'Dock-2026-10-31-055832.ips', 'crash', age=60)
        put(sysrep, 'Old-2026-01-01-000000.ips', 'crash', age=86400)
        expect('crashes: two since the boot, in both folders', run('plat.crashes'), ('Degraded', '2 reports'))
        os.remove(os.path.join(userrep, 'Safari-2026-10-31-055832.ips'))
        os.remove(os.path.join(sysrep, 'Dock-2026-10-31-055832.ips'))
        os.remove(os.path.join(sysrep, 'Old-2026-01-01-000000.ips'))

        expect('end of pass: nothing new', run('rel.end')[0], 'Pass')
        put(sysrep, 'Dock-2026-10-31-055832.ips', 'crash', age=60)
        expect('end of pass: a new report', run('rel.end'), ('Fail', 'WS same, 1 new reports'))
        os.remove(os.path.join(od, '.t0'))
        expect('end of pass: no start time is an Error', run('rel.end')[0], 'Error')
    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
