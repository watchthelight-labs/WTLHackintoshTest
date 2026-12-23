#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tests/test_buildid.py | author: watchthelight </wtl>
# tools/buildid.py: build ids (LC_UUID) of kexts, the index of releases, and the check of a panic or kext list.
# The kexts and the logs are made up here. bash tests/run.sh
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
import macho_fixture as F  # noqa: E402
import buildid as B  # noqa: E402

U1 = '11111111-AAAA-BBBB-CCCC-000000000001'   # Fake 1.0 release
U2 = '22222222-AAAA-BBBB-CCCC-000000000002'   # Fake 1.1 release
U3 = '33333333-AAAA-BBBB-CCCC-000000000003'   # a local build of 1.1: in no index
U4 = '44444444-AAAA-BBBB-CCCC-000000000004'   # Other 2.0
UAPPLE = '55555555-AAAA-BBBB-CCCC-000000000005'


def run(args, stdin=None):
    out = io.StringIO()
    old = sys.stdin
    if stdin is not None:
        sys.stdin = io.TextIOWrapper(io.BytesIO(stdin.encode()))
    try:
        with contextlib.redirect_stdout(out):
            rc = B.main(args)
    finally:
        sys.stdin = old
    return rc, out.getvalue()


def main():
    fails = []

    def expect(name, got, want):
        ok = got == want
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
        if not ok:
            fails.append(name)
            print('  got  %r\n  want %r' % (got, want))

    def has(name, text, *needles, **kw):
        bad = [n for n in needles if n not in text]
        bad += ['(must not contain) ' + n for n in kw.get('absent', ()) if n in text]
        expect(name, bad, [])

    # --- reading Mach-O files --------------------------------------------------------------------------------------
    expect('thin file', B.macho_ids(F.macho(U1)), [('x86_64', 11, U1)])
    expect('fat file: one entry per slice', B.macho_ids(F.fat((0x0100000C, F.macho(U2, cpu=0x0100000C)), (0x01000007, F.macho(U1)))),
           [('arm64', 11, U2), ('x86_64', 11, U1)])
    expect('stripped file still has its build id', B.macho_ids(F.macho(U1, symbols=None)), [('x86_64', 11, U1)])
    expect('text is no Mach-O', B.macho_ids(b'hello world, this is just some text file of more than 32 bytes'), [])
    expect('a Java class file is no fat Mach-O', B.macho_ids(b'\xca\xfe\xba\xbe\x00\x00\x00\x34' + b'\0' * 40), [])
    expect('a truncated file gives nothing and no error', B.macho_ids(F.macho(U1)[:60]), [])
    expect('empty input', B.macho_ids(b''), [])

    with tempfile.TemporaryDirectory() as tmp:
        def put(rel, data):
            p = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'wb') as fh:
                fh.write(data)
            return p

        def zipped(path, files):
            with zipfile.ZipFile(path, 'w') as z:
                for n, d in files:
                    z.writestr(n, d)
            return path

        # --- the index ---------------------------------------------------------------------------------------------
        k1 = [('Fake.kext/Contents/MacOS/Fake', F.macho(U1)), ('Fake.kext/Contents/Info.plist', F.info_plist('org.example.Fake', '1.0')),
              ('Fake.kext/Contents/Resources/fw.bin', b'firmware'), ('Fake.kext.dSYM/Contents/Resources/DWARF/Fake', F.macho(U1))]
        z1 = zipped(os.path.join(tmp, 'Fake-1.0.zip'), k1)
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, 'w') as z:
            z.writestr('Fake.kext/Contents/MacOS/Fake', F.macho(U2))
            z.writestr('Fake.kext/Contents/Info.plist', F.info_plist('org.example.Fake', '1.1'))
        z2 = zipped(os.path.join(tmp, 'Fake-1.1-ci.zip'), [('release.zip', inner.getvalue()), ('tool', F.macho(U4, filetype=F.EXECUTE))])
        z3 = zipped(os.path.join(tmp, 'Other-2.0.zip'), [('Contents/MacOS/Other', F.macho(U4)),
                                                         ('Contents/Info.plist', F.info_plist('org.example.Other', '2.0'))])
        ix = os.path.join(tmp, 'ix.json')
        rc, out = run(['index', '-o', ix, '--release', 'Fake 1.0', z1])
        expect('index of a zip: exit status', rc, 0)
        e = json.load(open(ix))['builds']
        expect('index of a zip: bundle id, version, build id', [(x['bundle_id'], x['version'], x['uuid']) for x in e],
               [('org.example.Fake', '1.0', U1)])
        expect('the dSYM is not a build of its own', len(e), 1)
        expect('the file name and release are kept', (e[0]['release'], e[0]['file']), ('Fake 1.0', 'Fake-1.0.zip!Fake.kext/Contents/MacOS/Fake'))
        run(['index', '-o', ix, '--merge', ix, '--release', 'Fake 1.1', z2])
        run(['index', '-o', ix, '--merge', ix, '--release', 'Other 2.0', z3])
        e = json.load(open(ix))['builds']
        expect('merged index, zip inside a zip, plist at the root of the artifact',
               sorted((x['bundle_id'], x['version'], x['uuid']) for x in e),
               sorted([('org.example.Fake', '1.0', U1), ('org.example.Fake', '1.1', U2), ('org.example.Other', '2.0', U4)]))
        expect('a tool without a bundle is not in the index', U4 in {x['uuid'] for x in e if x['bundle_id'] == 'org.example.Fake'}, False)
        run(['index', '-o', ix, '--merge', ix, '--release', 'Fake 1.0', z1])
        expect('indexing the same file twice adds nothing', len(json.load(open(ix))['builds']), 3)
        tp = os.path.join(tmp, 'f.tar.gz')
        with tarfile.open(tp, 'w:gz') as t:
            for n, d in k1[:2]:
                ti = tarfile.TarInfo(n)
                ti.size = len(d)
                t.addfile(ti, io.BytesIO(d))
        ix2 = os.path.join(tmp, 'ix2.json')
        run(['index', '-o', ix2, tp])
        expect('a tar.gz is read, the release defaults to its file name',
               [(x['version'], x['release']) for x in json.load(open(ix2))['builds']], [('1.0', 'f.tar.gz')])
        put('kextdir/Fake.kext/Contents/MacOS/Fake', F.macho(U2))
        put('kextdir/Fake.kext/Contents/Info.plist', F.info_plist('org.example.Fake', '1.1'))
        run(['index', '-o', ix2, os.path.join(tmp, 'kextdir')])
        expect('a kext folder is read', [(x['bundle_id'], x['version']) for x in json.load(open(ix2))['builds']], [('org.example.Fake', '1.1')])
        rc, _ = run(['index', '-o', ix2, put('empty/readme.txt', b'nothing here')])
        expect('nothing to index: exit status 2', rc, 2)
        rc, out = run(['show', os.path.join(tmp, 'kextdir')])
        has('show prints the build id', out, U2, 'x86_64')

        # --- checking logs --------------------------------------------------------------------------------------------
        panic = ('Backtrace (CPU 2), panicked thread: 0x1, Frame : Return Address\n0xffffffa0 : 0xffffff7f90001010\n'
                 '      Kernel Extensions in backtrace:\n'
                 '         org.example.Fake(1.1)[%s]@0xffffff7f90000000->0xffffff7f90003fff\n'
                 '            dependency: org.example.Other(2.0)[%s]@0xffffff7f91000000->0xffffff7f91003fff\n'
                 '            dependency: com.apple.iokit.IOPCIFamily(2.9)[%s]@0xffffff8021000000->0xffffff8021052fff\n'
                 '\nProcess name corresponding to current thread (0x1): kernel_task\n') % (U2, U4, UAPPLE)
        rc, out = run(['check', '--index', ix, put('a.txt', panic.encode())])
        expect('all builds known: exit status 0', rc, 0)
        has('release is named', out, 'ok       org.example.Fake (1.1)', 'Fake 1.1', 'ok       org.example.Other (2.0)', 'every build is in the index')
        has('Apple kexts are left out', out, absent=['com.apple'])
        rc, out = run(['check', '--index', ix, '--all', put('a.txt', panic.encode())])
        has('--all shows Apple kexts too (as unknown to this index)', out, 'com.apple.iokit.IOPCIFamily', 'UNKNOWN')
        rc, out = run(['check', '--index', ix, '-'], stdin=panic)
        expect('standard input works', rc, 0)

        bad = panic.replace('Fake(1.1)[' + U2, 'Fake(1.1)[' + U3)
        rc, out = run(['check', '--index', ix, put('b.txt', bad.encode())])
        expect('a build that is in no index: exit status 1', rc, 1)
        has('unknown build says which release has this version', out, 'UNKNOWN  org.example.Fake (1.1)', 'Fake 1.1', 'local build')
        bad = panic.replace('Other(2.0)[' + U4, 'Other(9.9)[' + U3)
        rc, out = run(['check', '--index', ix, put('b.txt', bad.encode())])
        has('unknown build of a version that was never released', out, 'UNKNOWN  org.example.Other (9.9)', 'in no index')
        bad = panic.replace('Fake(1.1)[' + U2, 'Fake(1.0)[' + U2)
        rc, out = run(['check', '--index', ix, put('b.txt', bad.encode())])
        has('the version number and the build id disagree', out, 'VERSION  org.example.Fake (1.0)', 'belongs to version 1.1', 'Fake 1.1')
        expect('a disagreement is exit status 1', rc, 1)
        bad = panic.replace('org.example.Fake(1.1)[' + U2, 'org.example.Renamed(1.1)[' + U2)
        rc, out = run(['check', '--index', ix, put('b.txt', bad.encode())])
        has('the bundle id and the build id disagree', out, 'ID       org.example.Renamed', 'belongs to org.example.Fake')

        stat = ('Index Refs Address            Size       Wired      Name (Version) UUID <Linked Against>\n'
                '    1    0 0xffffff7f8a1c2000 0x1e000    0x1e000    org.example.Fake (1.0) %s <5 4 3>\n'
                '    2    1 0xffffff7f8a300000 0x1000     0x1000     com.apple.driver.Thing (1.0) %s <5>\n') % (U1, UAPPLE)
        rc, out = run(['check', '--index', ix, put('c.txt', stat.encode())])
        has('kextstat / kmutil showloaded lines are read', out, 'ok       org.example.Fake (1.0)', 'Fake 1.0', absent=['com.apple'])

        # .panic file: the text is one JSON string with escaped newlines
        jp = ('{"bug_type":"210"}\n' + json.dumps({'macOSPanicString': panic}) + '\n').encode()
        rc, out = run(['check', '--index', ix, put('d.panic', jp)])
        has('a .panic file is read', out, 'ok       org.example.Fake (1.1)', 'ok       org.example.Other (2.0)')

        # same build in a release and in CI: the release comes first
        both = os.path.join(tmp, 'both.json')
        json.dump({'format': 1, 'builds': [
            {'uuid': U1, 'bundle_id': 'org.example.Fake', 'version': '1.0', 'release': 'Fake run 7', 'file': 'a'},
            {'uuid': U1, 'bundle_id': 'org.example.Fake', 'version': '1.0', 'release': 'Fake 1.0', 'file': 'b'}]}, open(both, 'w'))
        rc, out = run(['check', '--index', both, put('c.txt', stat.encode())])
        has('a release is named before a CI run', out, 'Fake 1.0 (+1 more)')
        rc, out = run(['check', '--index', both, '--json', put('c.txt', stat.encode())])
        d = json.loads(out)
        expect('--json lists every release', d['kexts'][0]['releases'], ['Fake 1.0', 'Fake run 7'])
        rc, out = run(['check', '--index', ix, '--index', both, put('c.txt', stat.encode())])
        expect('two indexes can be given', rc, 0)

        # --- bad input ------------------------------------------------------------------------------------------------
        nokext = 'panic(cpu 1 caller 0xffffff8000000000): invented\nBacktrace (CPU 1)\n0xffffffa0 : 0xffffff8000100000 mach_kernel : _panic + 0x81\n'
        rc, out = run(['check', '--index', ix, put('e.txt', nokext.encode())])
        expect('a panic without kexts: exit status 0', rc, 0)
        has('a panic without kexts says so', out, 'no third-party kext')
        cut = panic[:panic.index('org.example.Fake(1.1)[') + 40]
        rc, out = run(['check', '--index', ix, put('f.txt', cut.encode())])
        expect('a panic cut inside a build id: exit status 2', rc, 2)
        has('a cut panic says so', out, 'cut short')
        rc, out = run(['check', '--index', ix, put('g.txt', b'')])
        expect('an empty log is not a panic: exit status 2', rc, 2)
        rc, out = run(['check', '--index', ix, put('h.txt', b'hello world\nnothing\n')])
        expect('a junk file is not a panic: exit status 2', rc, 2)
        hdr = 'Index Refs Address            Size       Wired      Name (Version) UUID <Linked Against>\n'
        rc, out = run(['check', '--index', ix, put('i.txt', hdr.encode())])
        expect('a kextstat header without a kext is a list: exit status 0', rc, 0)
        rc, out = run(['check', '--index', ix, os.path.join(tmp, 'nothere')])
        expect('a missing log: exit status 2', rc, 2)
        try:
            run(['check', '--index', os.path.join(tmp, 'nothere.json'), put('a.txt', panic.encode())])
            got = 'no error'
        except SystemExit as e:
            got = 'exit'
        expect('a missing index stops with a message', got, 'exit')
        run_ = subprocess.run([sys.executable, os.path.join(HERE, '..', 'tools', 'buildid.py'), 'check', '--index', ix,
                               put('a.txt', panic.encode())], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        expect('runs as a program', (run_.returncode, 'Fake 1.1' in run_.stdout), (0, True))

    # --- the index that ships with the tool ------------------------------------------------------------------------------
    d = json.load(open(B.DEFAULT_INDEX))
    expect('shipped index: format', d['format'], 1)
    rows = d['builds']
    expect('shipped index: not empty', len(rows) > 50, True)
    expect('shipped index: every build id is a UUID in capitals', all(re.fullmatch(r'[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}', r['uuid']) for r in rows), True)
    expect('shipped index: every row has bundle id, version and release', all(r['bundle_id'] and r['version'] and r['release'] for r in rows), True)
    text = open(B.DEFAULT_INDEX).read()
    expect('shipped index: no local path or user name', [w for w in ('/Users/', 'C:\\\\', 'C:/', '/home/') if w in text], [])
    expect('shipped index: only bundles of the labs and the VoodooHDA build', sorted({r['bundle_id'].split('.')[1] for r in rows}), ['voodoo', 'watchthelight'])
    one = [r for r in rows if r['uuid'] == 'B57CC24F-2382-3CCF-9807-919CED410771']
    expect('shipped index: XeGfx 0.0.45 is found by its build id', [(r['bundle_id'], r['version']) for r in one], [('org.watchthelight.XeGfx', '0.0.45')])

    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
