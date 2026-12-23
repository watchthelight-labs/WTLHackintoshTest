# <wtl> project: hackintosh-feature-test | file: tests/macho_fixture.py | author: watchthelight </wtl>
# Helpers for the tests of tools/: a tiny 64-bit Mach-O file that the test writes itself (no real kext, no Mac needed).
import plistlib
import struct

KEXT, EXECUTE = 11, 2
# sections of the fixture, in the order n_sect counts them: (segment, name, address relative to the image, size)
LAYOUT = [('__TEXT', '__text', 0x1000, 0x400), ('__TEXT', '__const', 0x2000, 0x100), ('__DATA', '__data', 0x4000, 0x100)]
SYMBOLS = [  # (name, address, section number, kind)
    ('_alpha', 0x1000, 1, 'ext'), ('_alpha_alias', 0x1000, 1, 'local'), ('_beta', 0x1100, 1, 'ext'),
    ('__ZL5gamma', 0x1200, 1, 'local'), ('_const_tbl', 0x2000, 2, 'ext'), ('_a_variable', 0x4000, 3, 'ext'),
    ('_kprintf', 0, 0, 'undef'), ('main.c', 0, 0, 'stab'),
]


def uuid_bytes(u):
    return bytes.fromhex(u.replace('-', ''))


def macho(uuid, filetype=KEXT, symbols=SYMBOLS, base=0, cpu=0x01000007, layout=LAYOUT, text_size=0x4000):
    """A thin x86_64 image. base is the vmaddr of __TEXT (0 for a kext); symbols None: stripped (no LC_SYMTAB)."""
    strtab = b'\0'
    nl = b''
    for name, addr, sect, kind in (symbols or []):
        strx = len(strtab)
        strtab += name.encode() + b'\0'
        ntype = {'ext': 0x0F, 'local': 0x0E, 'undef': 0x01, 'stab': 0x24}[kind]
        nl += struct.pack('<IBBHQ', strx, ntype, sect, 0, base + addr if sect else addr)
    segs = {}
    for seg, sect, addr, size in layout:
        segs.setdefault(seg, []).append((sect, addr, size))
    cmds = b''
    n = 0
    for seg, sects in segs.items():
        va = base if seg == '__TEXT' else base + 0x4000
        vs = text_size if seg == '__TEXT' else 0x1000
        c = struct.pack('<II16sQQQQIIII', 0x19, 72 + 80 * len(sects), seg.encode(), va, vs, 0, vs, 5, 5, len(sects), 0)
        for sect, addr, size in sects:
            c += struct.pack('<16s16sQQIIIIIIII', sect.encode(), seg.encode(), base + addr, size, 0, 4, 0, 0, 0, 0, 0, 0)
        cmds += c
        n += 1
    cmds += struct.pack('<II', 0x1B, 24) + uuid_bytes(uuid)
    n += 1
    if symbols is not None:
        sizeofcmds = len(cmds) + 24
        symoff = 32 + sizeofcmds
        cmds += struct.pack('<6I', 2, 24, symoff, len(nl) // 16, symoff + len(nl), len(strtab))
        n += 1
        body = nl + strtab
    else:
        body = b''
    return struct.pack('<8I', 0xFEEDFACF, cpu, 3, filetype, n, len(cmds), 0, 0) + cmds + body


def fat(*slices):
    """slices: (cputype, bytes)"""
    head = struct.pack('>II', 0xCAFEBABE, len(slices))
    off = 8 + 20 * len(slices)
    off = (off + 15) & ~15
    table, data = b'', b''
    for cpu, b in slices:
        table += struct.pack('>IIIII', cpu, 3, off + len(data), len(b), 4)
        data += b + b'\0' * (-len(b) % 16)
    return head + table + b'\0' * (off - len(head) - len(table)) + data


def info_plist(bundle_id, version):
    return plistlib.dumps({'CFBundleIdentifier': bundle_id, 'CFBundleVersion': version,
                           'CFBundleShortVersionString': version, 'CFBundlePackageType': 'KEXT'})
