#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tools/panicmap.py | author: watchthelight </wtl>
"""Offline symbolication of a macOS kernel panic: names the kext frames of the backtrace from the kext binaries.

  panicmap.py PANIC --bin PATH [--bin PATH]... [--kernel PATH] [--index FILE]... [--all] [--json]

PANIC is a .panic file, the text of one (panic-string files), or - for standard input. Each --bin is a Mach-O file,
a kext folder, a dSYM folder, a folder of them, or a .zip of any of these (zips inside zips are opened).

What it does:
  1. reads "Kernel Extensions in backtrace": the build id (LC_UUID) and the load address range of each kext;
  2. finds the file with that build id among the --bin paths. A file with another build id is never used;
  3. turns every backtrace address inside a kext into SYMBOL + offset from the symbol table of that file:
     file address = address - load address + start of __TEXT, and the symbol must lie in the same section.
  4. with --kernel (a kernel of the same build, e.g. from a Kernel Debug Kit) names kernel frames too, using
     "Kernel slide" and "Kernel text base" of the panic. The addresses of kexts need no slide: the panic prints
     where the kext really sits.
A frame that cannot be named is printed with the reason (no file with this build id, stripped file, address in no
section, panic cut short) and is never guessed. If the panic already carries a name for the frame (boot-args
keepsyms=1), the two names are compared and a difference is shown. A symbol table has no symbol sizes, so the
name is the nearest symbol below the address in that section; a frame inside a function without a symbol gets the
previous function's name with a big offset, read it with care when the offset is large.

Exit status: 0 every kext frame is named, 1 at least one is not (or the kext list could not be read in full), 2 the input is not a panic or a file is unreadable.
Names are printed as they are in the symbol table (C++ names mangled; pipe through c++filt).
Python 3.9, standard library only.
"""
import argparse
import bisect
import io
import json
import os
import re
import struct
import sys
import zipfile

MAX_FILE = 512 * 1024 * 1024
MAX_DEPTH = 3
MAX_OFFSET = 0x10000   # a frame further than this from its symbol is not named
SPARSE_BYTES = 0x1000  # nor in a section with fewer symbols than one per this many bytes
HEX = r'0x[0-9a-fA-F]+'
FRAME_RE = re.compile(r'^\s*(?P<fp>' + HEX + r')\s*:\s*(?P<addr>' + HEX + r')(?P<rest>.*)$')
LABEL_RE = re.compile(r'^\s*(?P<bundle>\S+)\s*:\s*(?P<sym>\S+)(?:\s*\+\s*(?P<off>' + HEX + r'))?\s*$')
LABEL2_RE = re.compile(r'^\s*\(\s*(?P<bundle>[^\s)]+)\s*\+\s*(?P<off>' + HEX + r')\s*\)\s*$')
UUID = r'[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}'
KEXT_RE = re.compile(r'^\s*(?:dependency:\s*)?(?P<id>[A-Za-z0-9][A-Za-z0-9_.+-]*)\((?P<ver>[^)\s]*)\)'
                     r'(?:\[(?P<uuid>[0-9A-Fa-f-]*)\])?@(?P<start>0x[0-9a-fA-F]*)->(?P<end>0x[0-9a-fA-F]*)\s*$')
HEX16 = re.compile(r'^0x[0-9a-fA-F]{16}$')


# ---- panic text ----------------------------------------------------------------------------------------------------

def panic_text(raw):
    """The text of the panic: a .panic file is a line of JSON for the header and a line of JSON with the text."""
    s = raw.lstrip()
    if s.startswith('{'):
        for line in s.split('\n'):
            line = line.strip()
            if line.startswith('{') and 'macOSPanicString' in line:
                try:
                    t = json.loads(line).get('macOSPanicString')
                    if isinstance(t, str):
                        return t
                except ValueError:
                    pass
        # a JSON object that was cut off: the text is still readable with its newlines escaped
        if 'macOSPanicString' in s:
            return s.replace('\\n', '\n').replace('\\/', '/')
    return raw


def parse_panic(text):
    """dict with kexts, frames, kernel fields; raises ValueError when this is not a panic."""
    p = {'kexts': [], 'frames': [], 'notes': [], 'kernel_uuid': None, 'slide': None, 'text_base': None, 'os': None}
    lines = text.replace('\r\n', '\n').split('\n')
    in_kexts = False
    for n, line in enumerate(lines, 1):
        if 'Kernel Extensions in backtrace' in line:
            in_kexts = True
            continue
        if in_kexts:
            if not line.strip():
                in_kexts = False
            else:
                m = KEXT_RE.match(line)
                if m:
                    p['kexts'].append(kext_entry(m, n, p['notes']))
                elif line.strip():
                    p['notes'].append('line %d of the kext list cannot be read: %s' % (n, line.strip()[:70]))
                continue
        m = FRAME_RE.match(line)
        if m:
            p['frames'].append(frame_entry(m, n))
            continue
        for key, rx in (('kernel_uuid', r'^Kernel UUID:\s*(' + UUID + ')'), ('slide', r'^Kernel slide:\s*(' + HEX + ')'),
                        ('text_base', r'^Kernel text base:\s*(' + HEX + ')'), ('os', r'^Mac OS version:\s*(\S+)')):
            m = re.match(rx, line)
            if m and p[key] is None:
                p[key] = m.group(1).upper() if key == 'kernel_uuid' else (int(m.group(1), 16) if key != 'os' else m.group(1))
    if not p['frames']:
        raise ValueError('no backtrace in this input (lines like "0xffffffc98add8d80 : 0xffffff7fb6a84955 ...")')
    return p


def kext_entry(m, n, notes):
    u, st, en = m.group('uuid'), m.group('start'), m.group('end')
    e = {'id': m.group('id'), 'ver': m.group('ver'), 'uuid': None, 'start': None, 'end': None, 'line': n, 'cut': None}
    if u and re.fullmatch(UUID, u):
        e['uuid'] = u.upper()
    if HEX16.match(st) and HEX16.match(en):
        e['start'], e['end'] = int(st, 16), int(en, 16)
    if e['start'] is None:
        e['cut'] = 'its load address is cut short in the panic'
    elif e['uuid'] is None:
        e['cut'] = 'the panic has no build id for it' if not u else 'its build id is cut short in the panic'
    if e['cut']:
        notes.append('%s: %s' % (e['id'], e['cut']))
    return e


def frame_entry(m, n):
    f = {'line': n, 'fp': m.group('fp'), 'addr': int(m.group('addr'), 16), 'bundle': None, 'sym': None, 'off': None}
    rest = m.group('rest')
    for rx in (LABEL_RE, LABEL2_RE):
        lm = rx.match(rest)
        if lm:
            d = lm.groupdict()
            f['bundle'], f['sym'] = d['bundle'], d.get('sym')
            f['off'] = int(d['off'], 16) if d.get('off') else (0 if d.get('sym') else None)
            break
    return f


# ---- Mach-O --------------------------------------------------------------------------------------------------------

class Macho(object):
    """A 64-bit Mach-O image: build id, segments, sections and, on demand, the symbols."""

    def __init__(self, b, name):
        self.b, self.name = b, name
        self.uuid = None
        self.segments = []   # (name, vmaddr, vmsize)
        self.sections = []   # (segname, sectname, addr, size), in the order that n_sect counts
        self.symtab = None   # (symoff, nsyms, stroff, strsize)
        self._syms = None
        self.filetype = None

    @classmethod
    def slices(cls, b, name):
        if len(b) < 32:
            return []
        magic = struct.unpack('>I', b[:4])[0]
        if magic in (0xCAFEBABE, 0xCAFEBABF):
            wide = magic == 0xCAFEBABF
            n = struct.unpack('>I', b[4:8])[0]
            out = []
            if not 0 < n <= 8:
                return out
            for i in range(n):
                try:
                    if wide:
                        _, _, off, size = struct.unpack('>IIQQ', b[8 + 32 * i:32 + 32 * i])
                    else:
                        _, _, off, size, _ = struct.unpack('>IIIII', b[8 + 20 * i:28 + 20 * i])
                except struct.error:
                    break
                out += cls.slices(b[off:off + size], name)
            return out
        if struct.unpack('<I', b[:4])[0] != 0xFEEDFACF:
            return []  # 32-bit images and everything else are not read
        m = cls(b, name)
        return [m] if m._read() else []

    def _read(self):
        b = self.b
        try:
            _, _, _, self.filetype, ncmds, sizeofcmds = struct.unpack('<6I', b[:24])
            o, end = 32, min(len(b), 32 + sizeofcmds)
            for _ in range(min(ncmds, 1024)):
                if o + 8 > end:
                    break
                cmd, size = struct.unpack('<II', b[o:o + 8])
                if size < 8 or o + size > end:
                    break
                if cmd == 0x1B and size >= 24:
                    h = b[o + 8:o + 24].hex().upper()
                    self.uuid = '%s-%s-%s-%s-%s' % (h[:8], h[8:12], h[12:16], h[16:20], h[20:])
                elif cmd == 0x19 and size >= 72:
                    sn = b[o + 8:o + 24].split(b'\0')[0].decode('latin-1')
                    vmaddr, vmsize = struct.unpack('<QQ', b[o + 24:o + 40])
                    nsects = struct.unpack('<I', b[o + 64:o + 68])[0]
                    self.segments.append((sn, vmaddr, vmsize))
                    so = o + 72
                    for _ in range(nsects):
                        if so + 80 > o + size:
                            break
                        sect = b[so:so + 16].split(b'\0')[0].decode('latin-1')
                        seg = b[so + 16:so + 32].split(b'\0')[0].decode('latin-1')
                        addr, sz = struct.unpack('<QQ', b[so + 32:so + 48])
                        self.sections.append((seg, sect, addr, sz))
                        so += 80
                elif cmd == 0x2 and size >= 24:
                    self.symtab = struct.unpack('<4I', b[o + 8:o + 24])
                o += size
        except struct.error:
            return False
        return self.uuid is not None

    def text_vmaddr(self):
        for n, va, _ in self.segments:
            if n == '__TEXT':
                return va
        return None

    @property
    def nsyms(self):
        return self.symtab[1] if self.symtab else 0

    def symbols(self):
        """{section number (1 based): ([addresses], [names])}, sorted by address; names as in the string table."""
        if self._syms is not None:
            return self._syms
        out = {}
        if self.symtab:
            symoff, nsyms, stroff, strsize = self.symtab
            b = self.b
            raw = b[symoff:symoff + 16 * nsyms]
            nsyms = len(raw) // 16
            strtab = b[stroff:stroff + strsize]
            tmp = {}
            for strx, ntype, nsect, _desc, value in struct.iter_unpack('<IBBHQ', raw[:16 * nsyms]):
                if ntype & 0xE0 or (ntype & 0x0E) != 0x0E or nsect == 0 or strx >= len(strtab):
                    continue  # debugger entries, undefined, absolute and indirect symbols
                end = strtab.find(b'\0', strx)
                name = strtab[strx:end if end >= 0 else len(strtab)].decode('utf-8', 'replace')
                if name:
                    tmp.setdefault(nsect, []).append((value, 0 if ntype & 1 else 1, name))
            for nsect, lst in tmp.items():
                lst.sort()  # at one address the exported name comes first
                out[nsect] = ([x[0] for x in lst], [x[2] for x in lst])
        self._syms = out
        return out

    def lookup(self, vmaddr):
        """(symbol, offset) of an address in this image, or (None, reason)."""
        for i, (seg, sect, addr, size) in enumerate(self.sections, 1):
            if addr <= vmaddr < addr + size:
                if not self.nsyms:
                    return None, 'the file has no symbol table (stripped); use the build with symbols or its dSYM'
                addrs, names = self.symbols().get(i, ([], []))
                k = bisect.bisect_right(addrs, vmaddr) - 1
                if k < 0:
                    return None, 'no symbol at or below 0x%x in section %s,%s' % (vmaddr, seg, sect)
                first = bisect.bisect_left(addrs, addrs[k])  # the first symbol at that address
                off = vmaddr - addrs[k]
                if off > MAX_OFFSET or size > SPARSE_BYTES and size // len(addrs) > SPARSE_BYTES:
                    # a file stripped with -x keeps only exported symbols: the nearest one is not the function
                    return None, ('the nearest symbol %s is 0x%x bytes below the address and section %s,%s has %d symbols for %d bytes: '
                                  'probably stripped; use the build with symbols or its dSYM' % (names[first], off, seg, sect, len(addrs), size))
                return names[first], off
        for seg, va, vs in self.segments:
            if va <= vmaddr < va + vs:
                return None, 'address 0x%x is in segment %s but in no section' % (vmaddr, seg)
        return None, 'address 0x%x is outside the image' % vmaddr


# ---- finding the files ----------------------------------------------------------------------------------------------

def leaves(name, read, depth=0):
    data = read()
    if len(data) > MAX_FILE:
        return
    if data[:4] == b'PK\x03\x04' and depth < MAX_DEPTH:
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
            for zi in zf.infolist():
                if not zi.is_dir() and zi.file_size <= MAX_FILE:
                    for x in leaves(name + '!' + zi.filename, (lambda zi=zi: zf.read(zi)), depth + 1):
                        yield x
            return
        except (zipfile.BadZipFile, OSError, NotImplementedError, RuntimeError):
            pass
    yield name, data


def walk(top):
    if os.path.isfile(top):
        yield top, (lambda: open(top, 'rb').read())
        return
    for d, dirs, files in os.walk(top):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(d, f)
            yield p, (lambda p=p: open(p, 'rb').read())


def find_images(paths):
    """[Macho] of every 64-bit Mach-O image below the paths (the bytes of all of them are kept)."""
    out = []
    for top in paths:
        if not os.path.exists(top):
            raise IOError('no such file or folder: %s' % top)
        for name, reader in walk(top):
            for n, data in leaves(name.replace('\\', '/'), reader):
                out += Macho.slices(data, n)
    return out


# ---- symbolication --------------------------------------------------------------------------------------------------

def fmt_sym(sym, off):
    return '%s + 0x%x' % (sym, off) if off else sym


def best_image(images, uuid):
    c = [m for m in images if m.uuid == uuid]
    if not c:
        return None
    return sorted(c, key=lambda m: (-m.nsyms, m.name))[0]  # the one with symbols; a stripped copy is a last resort


def symbolicate(p, images, kernel_images, index):
    """One result per backtrace frame."""
    res = []
    for f in p['frames']:
        r = {'line': f['line'], 'addr': f['addr'], 'where': None, 'name': None, 'state': 'skipped', 'why': None,
             'panic_name': fmt_sym(f['sym'], f['off']) if f['sym'] else None, 'file': None}
        k = next((x for x in p['kexts'] if x['start'] is not None and x['start'] <= f['addr'] <= x['end']), None)
        if k:
            r['where'] = k['id']
            if f['bundle'] and f['bundle'] != k['id'] and f['bundle'] != 'mach_kernel':
                r.update(state='refused', why='the panic labels this frame %s but its address lies in %s' % (f['bundle'], k['id']))
            elif f['bundle'] == 'mach_kernel':
                r.update(state='refused', why='the panic labels this frame mach_kernel but its address lies in %s' % k['id'])
            else:
                kext_frame(r, k, f, images, index)
        elif f['bundle'] and f['bundle'] != 'mach_kernel':
            cut = next((x['cut'] for x in p['kexts'] if x['id'] == f['bundle'] and x['cut']), None)
            r.update(where=f['bundle'], state='refused', why=cut or 'the panic does not list the load address of %s '
                     '(the report is cut short, or the kext list is missing)' % f['bundle'])
        else:
            kernel_frame(r, p, f, kernel_images)
        res.append(r)
    return res


def kext_frame(r, k, f, images, index):
    if k['cut']:
        r.update(state='refused', why=k['cut'])
        return
    img = best_image(images, k['uuid'])
    if not img:
        near = [m for m in images if os.path.basename(m.name).lower() == k['id'].rsplit('.', 1)[-1].lower()]
        why = 'no file with build id %s among the --bin paths' % k['uuid']
        if near:
            why += ' (%s has build id %s: another build, not used)' % (near[0].name.rsplit('!', 1)[-1], near[0].uuid)
        hit = index.get(k['uuid'])
        if hit:
            why += '; the index says it is %s, %s' % (hit[0].get('release'), hit[0].get('file'))
        r.update(state='refused', why=why)
        return
    base = img.text_vmaddr()
    if base is None:
        r.update(state='refused', why='the file has no __TEXT segment')
        return
    sym, off = img.lookup(f['addr'] - k['start'] + base)
    r['file'] = img.name.rsplit('!', 1)[-1]
    if sym is None:
        r.update(state='refused', why=off)
    else:
        r.update(state='named', name=fmt_sym(sym, off), sym=sym, off=off)


def kernel_frame(r, p, f, kernel_images):
    r['where'] = 'mach_kernel'
    if not kernel_images:
        r.update(state='skipped', why='kernel frame (give --kernel to name it)')
        return
    if not p['kernel_uuid'] or p['slide'] is None or p['text_base'] is None:
        r.update(state='refused', why='the panic has no kernel UUID or slide')
        return
    img = best_image(kernel_images, p['kernel_uuid'])
    if not img:
        r.update(state='refused', why='no kernel with build id %s among the --kernel paths' % p['kernel_uuid'])
        return
    base = img.text_vmaddr()
    if base is None or base + p['slide'] != p['text_base']:
        r.update(state='refused', why='the slide of the panic does not fit this kernel (text base 0x%x + slide 0x%x is not 0x%x)' % (
            base or 0, p['slide'], p['text_base']))
        return
    if not any(va + p['slide'] <= f['addr'] < va + p['slide'] + vs for n, va, vs in img.segments if n == '__TEXT'):
        r.update(state='skipped', why='address is not in the kernel text')
        return
    sym, off = img.lookup(f['addr'] - p['slide'])
    r['file'] = img.name.rsplit('!', 1)[-1]
    if sym is None:
        r.update(state='refused', why=off)
    else:
        r.update(state='named', name=fmt_sym(sym, off), sym=sym, off=off)


def load_index(paths):
    out = {}
    for path in paths or []:
        try:
            with open(path, encoding='utf-8') as fh:
                for e in json.load(fh)['builds']:
                    out.setdefault(str(e['uuid']).upper(), []).append(e)
        except (OSError, ValueError, KeyError, TypeError):
            raise IOError('cannot read the index %s (a file made by buildid.py index)' % path)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog='panicmap.py', description=__doc__.split('\n')[0])
    ap.add_argument('panic', help='.panic file or its text; - for standard input')
    ap.add_argument('--bin', action='append', default=[], help='kext binary, kext or dSYM folder, folder or zip (repeat)')
    ap.add_argument('--kernel', action='append', default=[], help='kernel file of the same build (repeat)')
    ap.add_argument('--index', action='append', help='buildid.py index: says which release a missing build id is')
    ap.add_argument('--all', action='store_true', help='print kernel and other frames too')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    try:
        raw = sys.stdin.buffer.read() if a.panic == '-' else open(a.panic, 'rb').read()
        p = parse_panic(panic_text(raw.decode('utf-8', 'replace')))
        images = find_images(a.bin)
        kernels = find_images(a.kernel)
        index = load_index(a.index)
    except (IOError, ValueError) as e:
        print('panicmap: %s' % e, file=sys.stderr)
        return 2
    res = symbolicate(p, images, kernels, index)
    kext_res = [r for r in res if r['where'] not in (None, 'mach_kernel')]
    named = [r for r in kext_res if r['state'] == 'named']
    differ = [r for r in res if r['state'] == 'named' and r['panic_name'] and r['panic_name'] != r['name']]
    if a.json:
        json.dump({'frames': [dict(r, addr='0x%x' % r['addr']) for r in res], 'notes': p['notes']}, sys.stdout, indent=1)
        print()
    else:
        for i, r in enumerate(res):
            if r['where'] in (None, 'mach_kernel') and r['state'] == 'skipped' and not a.all:
                continue
            line = '#%-2d 0x%016x  %s' % (i, r['addr'], r['where'] or '?')
            if r['state'] == 'named':
                line += '  ' + r['name']
                if r['panic_name']:
                    line += '   (panic: same)' if r['panic_name'] == r['name'] else '   (DIFFERS, panic says %s)' % r['panic_name']
            elif r['state'] == 'refused':
                line += '  not named: ' + r['why']
            else:
                line += '  ' + r['why']
            print(line)
        for n in p['notes']:
            print('warning: ' + n)
        if not kext_res:
            print('no kext frames in this panic (the backtrace is all kernel)')
        else:
            print('kext frames: %d, named: %d, not named: %d%s' % (
                len(kext_res), len(named), len(kext_res) - len(named),
                ', %d with another name than the panic' % len(differ) if differ else ''))
    return 0 if len(named) == len(kext_res) and not p['notes'] else 1


if __name__ == '__main__':
    sys.exit(main())
