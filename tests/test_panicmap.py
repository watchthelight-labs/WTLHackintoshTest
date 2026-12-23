#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tests/test_panicmap.py | author: watchthelight </wtl>
# tools/panicmap.py: names kext frames from the symbol table, and refuses when it cannot be sure.  bash tests/run.sh
# The panic text and the kext are made up here (invented addresses and build ids); no real panic is stored.
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
import macho_fixture as F  # noqa: E402
import panicmap as P  # noqa: E402

UA = 'AAAAAAAA-1111-2222-3333-444444444444'   # the kext of the panic
UB = 'BBBBBBBB-1111-2222-3333-444444444444'   # another build of the same kext
UK = 'CCCCCCCC-1111-2222-3333-444444444444'   # the kernel
UD = 'DDDDDDDD-1111-2222-3333-444444444444'   # a kext that is only a dependency
START = 0xffffff7f90000000
KBASE, KSLIDE = 0xffffff8000200000, 0x1ece8000


def panic(frames, kexts=None, label=True, tail=True):
    """frames: [(address, label)]; kexts: lines of the kext list."""
    t = ('panic(cpu 2 caller 0xffffff7f90001234): invented fault\n'
         'Panicked task 0xffffff9000000000: 100 threads: pid 0: kernel_task\n'
         'Backtrace (CPU 2), panicked thread: 0xffffff9000001000, Frame : Return Address\n')
    for i, (a, lab) in enumerate(frames):
        t += '0xffffffa0000000%02x : 0x%016x%s\n' % (i * 16, a, (' ' + lab) if lab and label else '')
    if kexts is None:
        kexts = ['org.example.Fake(1.2.3)[%s]@0x%016x->0x%016x' % (UA, START, START + 0x3fff),
                 'dependency: com.apple.iokit.IOPCIFamily(2.9)[%s]@0xffffff8021000000->0xffffff8021052fff' % UD]
    if kexts:
        t += '      Kernel Extensions in backtrace:\n' + ''.join('         %s\n' % k for k in kexts)
    t += '\nProcess name corresponding to current thread (0xffffff9000001000): kernel_task\nBoot args: -v keepsyms=1\n'
    if tail:
        t += ('\nMac OS version:\n25G241\n\nKernel version:\nDarwin Kernel Version 25.6.0\nKernel UUID: %s\n'
              'KernelCache slide: 0x000000001ec00000\nKernel slide:      0x%016x\nKernel text base:  0x%016x\n'
              'System model name: MacBookPro16,1\n') % (UK, KSLIDE, KBASE + KSLIDE)
    return t


def run(args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = P.main(args)
    return rc, out.getvalue(), err.getvalue()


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

    with tempfile.TemporaryDirectory() as tmp:
        def put(rel, data):
            p = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'wb') as fh:
                fh.write(data)
            return p

        good = put('good/Fake', F.macho(UA))
        other = put('other/Fake', F.macho(UB))
        stripped = put('stripped/Fake', F.macho(UA, symbols=None))
        text = lambda frames, **kw: put('p%d.txt' % len(os.listdir(tmp)), panic(frames, **kw).encode())  # noqa: E731
        base = START + 0x0  # the kext's __TEXT starts here

        # --- known good --------------------------------------------------------------------------------------------
        fr = [(0xffffff8010000100, 'mach_kernel : _panic + 0x81'),
              (base + 0x1010, 'org.example.Fake'), (base + 0x1100, 'org.example.Fake'),
              (base + 0x1234, 'org.example.Fake'), (base + 0x2040, 'org.example.Fake')]
        rc, out, _ = run([text(fr, label=False), '--bin', good])
        has('named from the symbol table', out, '_alpha + 0x10', '_beta\n', '__ZL5gamma + 0x34', '_const_tbl + 0x40',
            'kext frames: 4, named: 4')
        expect('exit status 0 when every kext frame is named', rc, 0)
        has('an exported name wins over a local alias at one address', out, '_alpha + 0x10', absent=['_alpha_alias'])
        rc, out, _ = run([text(fr[1:2] + [(0xffffff8021000200, 'com.apple.iokit.IOPCIFamily : _x + 0x10')]), '--bin', good])
        has('a kext frame with no file is refused and says which kext', out, 'com.apple.iokit.IOPCIFamily  not named',
            'no file with build id ' + UD, '_alpha + 0x10')
        expect('a refused frame makes the exit status 1', rc, 1)
        has('the kernel frame is not shown and not counted', out, absent=['_panic', '0xffffff8010000100'])

        # --- names the panic already has (keepsyms=1) ----------------------------------------------------------------
        fr2 = [(base + 0x1010, 'org.example.Fake : _alpha + 0x10'), (base + 0x1100, 'org.example.Fake : _beta'),
               (base + 0x1234, 'org.example.Fake : _wrong + 0x1')]
        rc, out, _ = run([text(fr2), '--bin', good])
        has('same name as the panic is said so', out, '_alpha + 0x10   (panic: same)', '_beta   (panic: same)')
        has('a different name is shown, not hidden', out, '(DIFFERS, panic says _wrong + 0x1)', '1 with another name')

        # --- known bad: wrong build id -------------------------------------------------------------------------------
        rc, out, _ = run([text(fr[1:3]), '--bin', other])
        expect('wrong build id: exit status 1', rc, 1)
        has('wrong build id: refused with both ids', out, 'not named', UA, UB, 'another build, not used',
            absent=['_alpha', '_beta'])
        rc, out, _ = run([text(fr[1:3]), '--bin', other, '--bin', good])
        has('the right file is found among others', out, '_alpha + 0x10', absent=['  not named:'])

        # --- the end of the range is inclusive; a file stripped with -x is not trusted ---------------------------------
        wide = [('__TEXT', '__text', 0x1000, 0x3000)]
        dense = [('_alpha', 0x1000, 1, 'ext'), ('_b', 0x2000, 1, 'ext'), ('_c', 0x3000, 1, 'ext'), ('_omega', 0x3f00, 1, 'ext')]
        endf = put('end/Fake', F.macho(UA, symbols=dense, layout=wide))
        rc, out, _ = run([text([(START + 0x3fff, None)]), '--bin', endf])
        has('the last byte of the kext range is a kext frame and is named', out, '_omega + 0xff', 'kext frames: 1, named: 1')
        sparse = put('sparse/Fake', F.macho(UA, symbols=[dense[0]], layout=wide))
        rc, out, _ = run([text([(START + 0x2800, None)]), '--bin', sparse])
        has('a file with one exported symbol is not used for a far address', out, 'probably stripped', absent=['_alpha + 0x'])
        expect('a refusal for a sparse symbol table: exit status 1', rc, 1)
        huge = [('__TEXT', '__text', 0x1000, 0x20000)]
        many = [('_f%d' % i, 0x1000 + 0x100 * i, 1, 'ext') for i in range(40)]
        farf = put('far/Fake', F.macho(UA, symbols=many, layout=huge, text_size=0x30000))
        kx = ['org.example.Fake(1.2.3)[%s]@0x%016x->0x%016x' % (UA, START, START + 0x2ffff)]
        rc, out, _ = run([text([(START + 0x14000, None), (START + 0x1000 + 0x110, None)], kexts=kx), '--bin', farf])
        has('a far address from its symbol is refused, a near one is named', out, 'probably stripped', '_f1 + 0x10',
            'kext frames: 2, named: 1')

        # --- false positives ---------------------------------------------------------------------------------------
        rc, out, _ = run([text([(base + 0x1800, None)]), '--bin', good])
        has('address between two sections is not named after the symbol below it', out, 'in segment __TEXT but in no section',
            absent=['__ZL5gamma', '_beta'])
        rc, out, _ = run([text([(base + 0x20ff, None)]), '--bin', good])
        has('address in the const section stays in that section', out, '_const_tbl + 0xff', absent=['_beta'])
        rc, out, _ = run([text([(base + 0x3800, None)]), '--bin', good])
        has('address past the last section is refused', out, 'no section', absent=['_const_tbl'])
        rc, out, _ = run([text([(base + 0x4000, None)]), '--bin', good])
        has('address just past the kext is not a kext frame', out, 'no kext frames', absent=['_alpha'])
        rc, out, _ = run([text([(base + 0x1010, 'mach_kernel : _panic + 0x81')]), '--bin', good])
        has('a frame the panic calls kernel but that lies in the kext is refused', out, 'labels this frame mach_kernel',
            absent=['_alpha'])
        rc, out, _ = run([text([(base + 0x1010, 'org.other.Thing : _f + 0x1')]), '--bin', good])
        has('a frame labelled with another kext is refused', out, 'labels this frame org.other.Thing', absent=['_alpha'])
        rc, out, _ = run([text(fr[1:2]), '--bin', stripped])
        has('a stripped file is refused', out, 'stripped', absent=['_alpha'])
        rc, out, _ = run([text(fr[1:2]), '--bin', stripped, '--bin', good])
        has('the copy with symbols is used when a stripped one is there too', out, '_alpha + 0x10')

        # --- dSYM, zip, fat -------------------------------------------------------------------------------------------
        dsym = put('d/Fake.kext.dSYM/Contents/Resources/DWARF/Fake', F.macho(UA))
        rc, out, _ = run([text(fr[1:2]), '--bin', stripped, '--bin', os.path.dirname(dsym)])
        has('a dSYM names the frames of a stripped kext', out, '_alpha + 0x10')
        zp = os.path.join(tmp, 'rel.zip')
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, 'w') as z:
            z.writestr('Fake.kext/Contents/MacOS/Fake', F.macho(UA))
        with zipfile.ZipFile(zp, 'w') as z:
            z.writestr('inner.zip', inner.getvalue())
            z.writestr('notes.txt', 'hello')
        rc, out, _ = run([text(fr[1:2]), '--bin', zp])
        has('a file in a zip inside a zip is found', out, '_alpha + 0x10')
        fp = put('fat/Fake', F.fat((0x0100000C, F.macho(UB, cpu=0x0100000C)), (0x01000007, F.macho(UA))))
        rc, out, _ = run([text(fr[1:2]), '--bin', fp])
        has('the slice with the right build id of a fat file is used', out, '_alpha + 0x10')

        # --- kernel and slide -----------------------------------------------------------------------------------------
        ksyms = [('_panic', 0x1000, 1, 'ext'), ('_other', 0x1200, 1, 'ext')]
        kern = put('k/kernel', F.macho(UK, filetype=F.EXECUTE, symbols=ksyms, base=KBASE))
        kf = [(KBASE + KSLIDE + 0x1081, 'mach_kernel : _panic + 0x81'), (base + 0x1010, None)]
        rc, out, _ = run([text(kf), '--bin', good, '--kernel', kern, '--all'])
        has('a kernel frame is named with the slide taken off', out, '_panic + 0x81   (panic: same)', '_alpha + 0x10')
        rc, out, _ = run([text(kf), '--bin', good, '--all'])
        has('without --kernel a kernel frame is left alone', out, 'give --kernel', absent=['_panic'])
        bad_kern = put('k2/kernel', F.macho(UB, filetype=F.EXECUTE, symbols=ksyms, base=KBASE))
        rc, out, _ = run([text(kf), '--bin', good, '--kernel', bad_kern, '--all'])
        has('a kernel with another build id is refused', out, 'no kernel with build id', absent=['_panic +'])
        slid = put('k3/kernel', F.macho(UK, filetype=F.EXECUTE, symbols=ksyms, base=KBASE + 0x1000))
        rc, out, _ = run([text(kf), '--bin', good, '--kernel', slid, '--all'])
        has('a slide that does not fit the kernel is refused', out, 'does not fit', absent=['_panic +'])

        # --- panic without kexts, cut short, not a panic -------------------------------------------------------------
        rc, out, _ = run([text(fr[:1], kexts=[]), '--bin', good])
        expect('a panic without kext frames: exit status 0', rc, 0)
        has('a panic without kext frames says so', out, 'no kext frames')
        rc, out, _ = run([text([(base + 0x1010, 'org.example.Fake : _alpha + 0x10')], kexts=[]), '--bin', good])
        has('a kext frame without a kext list is refused', out, 'does not list the load address', absent=['_alpha'])
        cut = ['org.example.Fake(1.2.3)[%s]@0x%016x->0xffffff7f9000' % (UA, START)]
        rc, out, _ = run([text(fr[1:2], kexts=cut), '--bin', good])
        has('a cut load address is warned about, not guessed', out, 'warning: org.example.Fake: its load address is cut short',
            absent=['_alpha'])
        expect('a cut kext list: exit status 1', rc, 1)
        rc, out, _ = run([text([(base + 0x1010, 'org.example.Fake : _alpha + 0x10')], kexts=cut), '--bin', good])
        has('a cut load address: a frame that names the kext is refused', out, 'not named: its load address is cut short',
            absent=['_alpha + 0x10   ('])
        cut = ['org.example.Fake(1.2.3)[AAAAAAAA-1111-22]@0x%016x->0x%016x' % (START, START + 0x3fff)]
        rc, out, _ = run([text(fr[1:2], kexts=cut), '--bin', good])
        has('a cut build id is refused', out, 'not named: its build id is cut short', absent=['_alpha'])
        old = ['org.example.Fake(1.2.3)@0x%016x->0x%016x' % (START, START + 0x3fff)]
        rc, out, _ = run([text(fr[1:2], kexts=old), '--bin', good])
        has('an old panic without build ids is refused', out, 'not named: the panic has no build id for it', absent=['_alpha'])
        rc, out, err = run([put('junk.txt', b'this is not a panic\n'), '--bin', good])
        expect('not a panic: exit status 2', rc, 2)
        has('not a panic: says why', err, 'no backtrace')
        rc, out, err = run([put('empty.txt', b''), '--bin', good])
        expect('an empty file: exit status 2', rc, 2)
        rc, out, err = run([os.path.join(tmp, 'nothere'), '--bin', good])
        expect('a missing panic file: exit status 2', rc, 2)
        rc, out, err = run([text(fr[1:2]), '--bin', os.path.join(tmp, 'nothere')])
        expect('a missing --bin: exit status 2', rc, 2)
        rc, out, err = run([text(fr[1:2]), '--bin', put('x/garbage', b'\xca\xfe\xba\xbe' + b'\0' * 40)])
        expect('a file that only looks like a Mach-O is skipped: exit status 1', rc, 1)

        # --- a .panic file (JSON) and the index hint ------------------------------------------------------------------
        body = panic(fr[1:3], label=False)
        jp = put('Kernel-x.panic', ('{"bug_type":"210","os_version":"macOS 26.7.1 (25G241)"}\n'
                                    + json.dumps({'macOSPanicString': body, 'macOSProcessedStackshotData': 'eA=='}) + '\n').encode())
        rc, out, _ = run([jp, '--bin', good])
        has('a .panic file with JSON is read', out, '_alpha + 0x10', '_beta\n')
        ix = put('ix.json', json.dumps({'format': 1, 'builds': [{'uuid': UA, 'release': 'Fake 1.2.3', 'file': 'Fake-1.2.3.zip!Fake'}]}).encode())
        rc, out, _ = run([jp, '--index', ix])
        has('a missing build id is looked up in the index', out, 'Fake 1.2.3', 'Fake-1.2.3.zip')
        rc, out, _ = run([jp, '--bin', good, '--json'])
        d = json.loads(out)
        expect('--json gives the names', [f['name'] for f in d['frames'] if f['state'] == 'named'], ['_alpha + 0x10', '_beta'])

        # --- as a program --------------------------------------------------------------------------------------------
        r = subprocess.run([sys.executable, os.path.join(HERE, '..', 'tools', 'panicmap.py'), text(fr[1:2]), '--bin', good],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        expect('runs as a program', (r.returncode, '_alpha + 0x10' in r.stdout), (0, True))

    print('%s' % ('FAILED: ' + ', '.join(fails) if fails else 'all passed'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
