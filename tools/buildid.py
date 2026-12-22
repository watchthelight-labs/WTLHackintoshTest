#!/usr/bin/env python3
# <wtl> project: hackintosh-feature-test | file: tools/buildid.py | author: watchthelight </wtl>
"""Which exact build ran? Maps the build ids (LC_UUID) in a kext list or a panic to the release they came from.

  buildid.py check [--index FILE]... [--all] [--json] LOG|-   every loaded third-party kext and its release
  buildid.py index [--release NAME] [--merge OLD.json] -o OUT.json PATH...   make or extend an index
  buildid.py show PATH...                                      print the build ids of Mach-O files

LOG is a panic report (.panic, or the text of one), `kextstat` or `kmutil showloaded` output. PATH is a Mach-O file,
a kext folder, a folder of them, or a .zip / .tar.gz of any of these (archives inside archives are opened, 3 deep).
Without --index the tool reads data/builds.json next to this file: the kexts released by watchthelight-labs.

Every kext is reported as one of
  ok       the build id is in the index, with this bundle id and version
  VERSION  the build id is in the index but belongs to another version than the one printed in the log
  ID       the build id is in the index under another bundle id
  UNKNOWN  the build id is in no index (a local build, a build that was never released, or a file that was changed)
Kexts from Apple (com.apple.*) are left out unless --all is given.
Exit status: 0 every kext is ok, 1 at least one kext is not ok, 2 the input could not be used.
Python 3.9, standard library only.
"""
import argparse
import io
import json
import os
import plistlib
import re
import struct
import sys
import tarfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_INDEX = os.path.join(HERE, 'data', 'builds.json')
MAX_FILE = 256 * 1024 * 1024  # a kext or an archive of one is far smaller; bigger files are skipped
MAX_DEPTH = 3
CPU = {0x7: 'i386', 0x01000007: 'x86_64', 0xC: 'arm', 0x0100000C: 'arm64', 0x0200000C: 'arm64_32'}
MH_KEXT_BUNDLE = 11


# ---- Mach-O --------------------------------------------------------------------------------------------------

def macho_ids(b):
    """[(arch, filetype, uuid)] for every slice of a thin or fat Mach-O image; [] when b is none or has no LC_UUID."""
    out = []
    if len(b) < 32:
        return out
    magic = struct.unpack('>I', b[:4])[0]
    if magic in (0xCAFEBABE, 0xCAFEBABF):  # fat; a Java class file also starts with CAFEBABE, the count test drops it
        wide = magic == 0xCAFEBABF
        n = struct.unpack('>I', b[4:8])[0]
        if n == 0 or n > 8:
            return out
        for i in range(n):
            if wide:
                o = 8 + 32 * i
                if o + 32 > len(b):
                    break
                _, _, off, size = struct.unpack('>IIQQ', b[o:o + 24])
            else:
                o = 8 + 20 * i
                if o + 20 > len(b):
                    break
                _, _, off, size, _ = struct.unpack('>IIIII', b[o:o + 20])
            out += macho_ids(b[off:off + size])
        return out
    m = struct.unpack('<I', b[:4])[0]
    if m not in (0xFEEDFACF, 0xFEEDFACE):
        return out
    cpu, _, ftype, ncmds, sizeofcmds = struct.unpack('<5I', b[4:24])
    o = 32 if m == 0xFEEDFACF else 28
    end = min(len(b), o + sizeofcmds)
    for _ in range(min(ncmds, 512)):
        if o + 8 > end:
            break
        cmd, size = struct.unpack('<II', b[o:o + 8])
        if size < 8 or o + size > end:
            break
        if cmd == 0x1B and size >= 24:
            out.append((CPU.get(cpu, '0x%x' % cpu), ftype, fmt_uuid(b[o + 8:o + 24])))
        o += size
    return out


def fmt_uuid(raw):
    h = raw.hex().upper()
    return '%s-%s-%s-%s-%s' % (h[:8], h[8:12], h[12:16], h[16:20], h[20:])


def bundle_info(plist_bytes):
    try:
        d = plistlib.loads(plist_bytes)
    except Exception:
        return None, None
    if not isinstance(d, dict):
        return None, None
    ident, ver = d.get('CFBundleIdentifier'), d.get('CFBundleVersion') or d.get('CFBundleShortVersionString')
    return (ident if isinstance(ident, str) else None), (ver if isinstance(ver, str) else None)


# ---- reading PATHs: folders, archives ------------------------------------------------------------------------

def plist_path_of(path):
    """Contents/Info.plist for a binary at .../Contents/MacOS/NAME, else None."""
    parts = path.replace('\\', '/').split('/')
    if len(parts) >= 3 and parts[-2] == 'MacOS' and parts[-3] == 'Contents':
        return '/'.join(parts[:-2] + ['Info.plist'])
    return None


def walk_dir(root):
    """(name, reader) for every file below root; reader() returns the bytes."""
    if os.path.isfile(root):
        yield root.replace('\\', '/'), (lambda p=root: open(p, 'rb').read())
        return
    for d, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(d, f)
            yield p.replace('\\', '/'), (lambda p=p: open(p, 'rb').read())


def leaves(name, read, depth=0):
    """Yield (name, bytes) of every file below an archive or file; names inside an archive read 'archive!inner'."""
    data = read()
    if len(data) > MAX_FILE:
        return
    kind = None
    if data[:4] == b'PK\x03\x04':
        kind = 'zip'
    elif data[:2] == b'\x1f\x8b' or (len(data) > 262 and data[257:262] == b'ustar'):
        kind = 'tar'
    if kind and depth < MAX_DEPTH:
        try:
            if kind == 'zip':
                zf = zipfile.ZipFile(io.BytesIO(data))
                for zi in zf.infolist():
                    if zi.is_dir() or zi.file_size > MAX_FILE:
                        continue
                    for n, b in leaves(name + '!' + zi.filename, (lambda zi=zi: zf.read(zi)), depth + 1):
                        yield n, b
            else:
                tf = tarfile.open(fileobj=io.BytesIO(data))
                for ti in tf.getmembers():
                    if not ti.isfile() or ti.size > MAX_FILE:
                        continue
                    for n, b in leaves(name + '!' + ti.name, (lambda ti=ti: tf.extractfile(ti).read()), depth + 1):
                        yield n, b
            return
        except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError, NotImplementedError, RuntimeError):
            pass  # not an archive after all, or a broken one: treat it as a plain file
    yield name, data


def collect(paths, release=None):
    """Index entries for every Mach-O with an LC_UUID below the paths."""
    files = {}  # name -> bytes, so that Info.plist can be found next to its binary
    macho = []
    for top in paths:
        if not os.path.exists(top):
            raise SystemExit('buildid: no such file or folder: %s' % top)
        for name, reader in walk_dir(top):
            for n, b in leaves(name, reader):
                if '.dSYM/' in n.replace('\\', '/'):
                    continue  # the debug file carries the same build id as the binary; not a build of its own
                ids = macho_ids(b)
                if ids:
                    macho.append((n, ids))
                elif n.endswith('Info.plist'):
                    files[n] = b
    entries = []
    for n, ids in macho:
        ident = ver = None
        pp = None
        if '!' in n:
            outer, inner = n.rsplit('!', 1)
            p = plist_path_of(inner)
            pp = outer + '!' + p if p else None
        else:
            pp = plist_path_of(n)
        if pp and pp in files:
            ident, ver = bundle_info(files[pp])
        for arch, ftype, uuid in ids:
            if ftype != MH_KEXT_BUNDLE and not ident:
                continue  # not a kext and not part of a bundle: a tool or a library, no use for this index
            entries.append({'uuid': uuid, 'bundle_id': ident, 'version': ver, 'arch': arch,
                            'release': release or archive_name(n), 'file': display_name(n)})
    return entries


def archive_name(n):
    return os.path.basename(n.split('!')[0])


def display_name(n):
    first, _, rest = n.partition('!')
    return os.path.basename(first) + ('!' + rest if rest else '')


# ---- the index -------------------------------------------------------------------------------------------------

def load_index(path):
    try:
        with open(path, encoding='utf-8') as fh:
            d = json.load(fh)
        builds = d['builds']
        assert isinstance(builds, list)
    except (OSError, ValueError, KeyError, AssertionError):
        raise SystemExit('buildid: cannot read the index %s (a file made by "buildid.py index")' % path)
    for e in builds:
        e['uuid'] = str(e.get('uuid', '')).upper()
    return builds


def save_index(path, entries):
    seen, out = set(), []
    for e in entries:
        k = (e['uuid'], e['release'], e['file'], e['arch'])
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    out.sort(key=lambda e: (e.get('bundle_id') or '', e.get('version') or '', e['uuid'], e['release'], e['file']))
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump({'format': 1, 'builds': out}, fh, indent=1, sort_keys=True)
        fh.write('\n')


# ---- reading a log -----------------------------------------------------------------------------------------------

UUID = r'[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}'
# panic:   org.watchthelight.XeGfx(0.0.45)[B57CC24F-...]@0xffffff7fb69f8000->0x...
# kextstat / kmutil showloaded:   178  0 0xffffff7f8a1c2000 0x1e000 0x1e000 org.watchthelight.XeGfx (0.0.48) B57CC24F-... <5 4 3>
KEXT_RE = re.compile(r'(?P<id>[A-Za-z0-9][A-Za-z0-9_.+-]*)\s*\((?P<ver>[^)\s]+)\)\s*\[?(?P<uuid>' + UUID + r')\]?')
CUT_RE = re.compile(r'(?P<id>[A-Za-z0-9][A-Za-z0-9_.+-]*)\s*\((?P<ver>[^)\s]+)\)\s*\[(?P<rest>[0-9A-Fa-f-]{0,35})(?:\]|$)')


# what a panic or a kext list has even when it names no third-party kext
MARKER_RE = re.compile(r'panic\(|Kernel Extensions in backtrace|Index\s+Refs\s+Address|^Backtrace\b', re.M)


def read_log(text):
    """(kexts, notes): kexts is [{'id','ver','uuid','dependency'}] without duplicates, in the order of the log."""
    text = text.replace('\\n', '\n').replace('\\/', '/')  # the JSON of a .panic file holds the text in one string
    kexts, seen, notes = [], set(), []
    for n, line in enumerate(text.split('\n'), 1):
        m = KEXT_RE.search(line)
        if m:
            k = (m.group('id'), m.group('ver'), m.group('uuid').upper())
            if k not in seen:
                seen.add(k)
                kexts.append({'id': k[0], 'ver': k[1], 'uuid': k[2], 'dependency': 'dependency:' in line[:m.start() + 1]})
            continue
        c = CUT_RE.search(line)
        if c and not re.fullmatch(UUID, c.group('rest')):
            notes.append('line %d is cut short (build id incomplete): %s' % (n, line.strip()[:80]))
    return kexts, notes


def judge(kext, by_uuid, by_name):
    """(state, text, entries) for one kext of the log."""
    hits = by_uuid.get(kext['uuid'], [])
    if hits:
        ids = {h.get('bundle_id') for h in hits if h.get('bundle_id')}
        vers = {h.get('version') for h in hits if h.get('version')}
        rel = sorted({h['release'] for h in hits}, key=lambda r: (' run ' in r, r))
        where = rel[0] + (' (+%d more)' % (len(rel) - 1) if len(rel) > 1 else '')
        if ids and kext['id'] not in ids:
            return 'ID', 'build id belongs to %s %s (%s); the log says %s' % (
                '/'.join(sorted(ids)), '/'.join(sorted(vers)) or '?', where, kext['id']), hits
        if vers and kext['ver'] not in vers:
            return 'VERSION', 'build id belongs to version %s (%s); the log says %s' % (
                '/'.join(sorted(vers)), where, kext['ver']), hits
        return 'ok', where, hits
    same = by_name.get((kext['id'], kext['ver']), [])
    if same:
        rel = sorted({h['release'] for h in same})
        return 'UNKNOWN', 'version %s is in the index with other build ids (%s): a local build, or a file that was rebuilt' % (
            kext['ver'], rel[0] + (' +%d' % (len(rel) - 1) if len(rel) > 1 else '')), []
    return 'UNKNOWN', 'in no index', []


def cmd_check(a):
    builds = []
    for p in (a.index or [DEFAULT_INDEX]):
        builds += load_index(p)
    by_uuid, by_name = {}, {}
    for e in builds:
        by_uuid.setdefault(e['uuid'], []).append(e)
        by_name.setdefault((e.get('bundle_id'), e.get('version')), []).append(e)
    try:
        raw = sys.stdin.buffer.read() if a.log == '-' else open(a.log, 'rb').read()
    except OSError as e:
        print('buildid: cannot read %s: %s' % (a.log, e.strerror), file=sys.stderr)
        return 2
    text = raw.decode('utf-8', 'replace')
    kexts, notes = read_log(text)
    if not kexts and not notes and not MARKER_RE.search(text):
        print('buildid: no kext lines found in %s: not a panic, kextstat or kmutil showloaded output' % a.log, file=sys.stderr)
        return 2
    rows = []
    for k in kexts:
        if not a.all and k['id'].startswith('com.apple.'):
            continue
        state, text, hits = judge(k, by_uuid, by_name)
        rows.append({'state': state, 'bundle_id': k['id'], 'version': k['ver'], 'uuid': k['uuid'],
                     'dependency': k['dependency'], 'note': text, 'releases': sorted({h['release'] for h in hits})})
    if a.json:
        json.dump({'kexts': rows, 'notes': notes}, sys.stdout, indent=1)
        print()
    else:
        for r in rows:
            print('%-8s %s (%s) %s  %s' % (r['state'], r['bundle_id'], r['version'], r['uuid'], r['note']))
        for n in notes:
            print('warning: ' + n)
        if not rows:
            print('no third-party kext in this input' if kexts or not notes else 'no kext lines found in this input')
        elif all(r['state'] == 'ok' for r in rows):
            print('every build is in the index')
    if notes and not rows:
        return 2
    return 0 if all(r['state'] == 'ok' for r in rows) and not notes else 1


def cmd_index(a):
    old = load_index(a.merge) if a.merge else []
    entries = old + collect(a.paths, a.release)
    if not entries:
        print('buildid: no Mach-O file with a build id found', file=sys.stderr)
        return 2
    save_index(a.out, entries)
    print('%s: %d entries, %d build ids' % (a.out, len(entries), len({e['uuid'] for e in entries})))
    return 0


def cmd_show(a):
    found = 0
    for top in a.paths:
        if not os.path.exists(top):
            raise SystemExit('buildid: no such file or folder: %s' % top)
        for name, reader in walk_dir(top):
            for n, b in leaves(name, reader):
                for arch, ftype, uuid in macho_ids(b):
                    found += 1
                    print('%s  %-8s type %-2d %s' % (uuid, arch, ftype, n))
    return 0 if found else 2


def main(argv=None):
    ap = argparse.ArgumentParser(prog='buildid.py', description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd')
    c = sub.add_parser('check', help='list the kexts of a log with the release of each build')
    c.add_argument('log', help='panic, kextstat or kmutil showloaded output; - for standard input')
    c.add_argument('--index', action='append', help='an index file (repeat for more); default: data/builds.json')
    c.add_argument('--all', action='store_true', help='include com.apple.* kexts')
    c.add_argument('--json', action='store_true')
    i = sub.add_parser('index', help='make an index from release files')
    i.add_argument('paths', nargs='+')
    i.add_argument('-o', '--out', required=True)
    i.add_argument('--release', help='release name for every file given (default: the archive file name)')
    i.add_argument('--merge', help='an index to extend')
    s = sub.add_parser('show', help='print the build ids of Mach-O files')
    s.add_argument('paths', nargs='+')
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 2
    return {'check': cmd_check, 'index': cmd_index, 'show': cmd_show}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
