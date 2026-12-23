# Panic tools

Two small command line tools for working out which build of a kext ran and where it panicked. Python 3.9, standard library only, one file each, no Mac needed. Both live in `tools/`. The tests are `tests/test_buildid.py` and `tests/test_panicmap.py` (`bash tests/run.sh` runs them with the rest).

## Why

Every Mach-O file has a build id, the `LC_UUID`. A panic prints it for each kext in the backtrace, and so do `kextstat` and `kmutil showloaded`:

```
org.example.Fake(1.2.3)[AAAAAAAA-1111-2222-3333-444444444444]@0xffffff7f90000000->0xffffff7f90003fff
```

The version number is not enough. A local build, a CI build and the release of the same version have different build ids, and a bug report that says "version 1.2.3" can mean any of them. The build id says which file it was.

## buildid.py: which build ran

```
python3 tools/buildid.py check panic.txt          # a panic, or kextstat / kmutil showloaded output
kextstat | python3 tools/buildid.py check -
python3 tools/buildid.py check --all panic.txt    # also com.apple.* kexts
python3 tools/buildid.py check --json panic.txt
```

It prints one line for each loaded kext that is not from Apple:

| State | Meaning |
|---|---|
| `ok` | The build id is in the index, with this bundle id and version. The release is printed. |
| `VERSION` | The build id is in the index, but for another version than the log says. |
| `ID` | The build id is in the index under another bundle id. |
| `UNKNOWN` | The build id is in no index: a local build, a build that was never released, or a file that was changed. If the same version is in the index with other build ids, the line says so. |

A log line that is cut in the middle of a build id is reported as a warning (and the exit status is 2 when nothing else could be read). Exit status: 0 every kext is `ok`, 1 at least one is not, 2 the input could not be used. A panic or kext list with no third-party kext prints "no third-party kext" and exits with 0. A file with neither a panic line, a kext list header nor a kext line (empty, junk, the wrong file) exits with 2.

### The index

`tools/data/builds.json` lists the build ids of the files that watchthelight-labs has published: the files of GitHub releases and the CI artifacts of the public repositories. It has the build id, bundle id, version, release (the repository and the tag, or `run <number>` for a CI artifact), the file name and the architecture. It lists kexts only. The `mtkwifi` recovery tool in the WTLWireless bundles is not in it.

To make your own, or to add a local build:

```
python3 tools/buildid.py index -o mine.json --release "my build" MyKext.kext
python3 tools/buildid.py index -o mine.json --merge mine.json --release "my 2nd build" path/to/Release.zip
python3 tools/buildid.py check --index tools/data/builds.json --index mine.json panic.txt
```

A PATH can be a Mach-O file, a kext folder, a folder of them, or a `.zip`, `.tar.gz` of any of these (archives inside archives are opened, three levels deep). The bundle id and version come from `Contents/Info.plist` next to the binary. The files inside a `.dSYM` folder are skipped, they carry the build id of the binary. `buildid.py show PATH` prints the build ids of the files.

To add a release to the shipped index, run `index --merge tools/data/builds.json -o tools/data/builds.json --release "<repository> <tag>" <the zip>`. Add only files that were released or built by the CI of a public repository.

## panicmap.py: name the frames of a panic

```
python3 tools/panicmap.py panic.txt --bin XeGfx-0.0.45.zip
python3 tools/panicmap.py Kernel-2026-10-28-061910.panic --bin Releases/ --bin build/XeGfx.kext.dSYM
python3 tools/panicmap.py panic.txt --bin Releases/ --kernel kernel.release.x86_64 --all
python3 tools/panicmap.py panic.txt --index tools/data/builds.json     # no files: only says which release to fetch
```

`--bin` is a Mach-O file, a kext or dSYM folder, a folder of them, or a zip of any of these. Give it the release zips of every version you want to look at. The tool picks the file by build id.

What it does for each frame in the backtrace:

1. Reads the load address range and build id of each kext from "Kernel Extensions in backtrace". The addresses in a panic are where the kext really sits, the kernel slide is already in them. A kext starts at the start of its `__TEXT` segment, so the address in the file is `address - load address + start of __TEXT` (the start is 0 for a kext).
2. Takes only a file with the same build id. A file of another build is never used, the tool says which build id it has instead.
3. Looks up the address in the symbol table of that file. The symbol must be in the same section as the address. A symbol table has no sizes, so a frame in a function that has no symbol would get the name of the function before it; the section check stops it at the end of the section. A frame more than 64 KiB above its symbol, or in a section with fewer than one symbol per 4 KiB, is not named: such a file was probably stripped with `-x`, which keeps only the exported symbols.
4. With `--kernel` (a kernel of the same build, for example from the Kernel Debug Kit) kernel frames are named too. The tool takes the build id from "Kernel UUID", and checks that `__TEXT` start + "Kernel slide" is "Kernel text base" before it uses the file.

If the panic already has a name for the frame (boot-args `keepsyms=1`) the two are compared: `(panic: same)` or `(DIFFERS, panic says ...)`.

A frame that cannot be named is printed with the reason and counted:

- no file with this build id (with the release from `--index`, if there is one)
- the file is stripped, or has so few symbols that the nearest one cannot be the function (use the kext built with symbols, or its dSYM)
- the address is in no section of the file
- the load address or the build id of the kext is cut short in the panic, or the panic has no kext list
- the panic labels the frame with another kext than the one whose range holds the address

Exit status: 0 every kext frame is named, 1 at least one is not (or the kext list could not be read in full), 2 the input is not a panic or a file cannot be read. Names are printed as in the symbol table; C++ names stay mangled (`c++filt` reads them).

The shipped kexts are built with `-g0`, so there is no dSYM to look at, but their release zips keep the symbol table, and that is all this tool needs. For a build that you strip, keep a copy with symbols.

### What was and was not tested

- Names, sections, slide, fat files, zips, dSYM folders and every refusal above are tested with a made-up panic and a tiny Mach-O file that the test writes. Run on real panic reports of two released XeGfx builds, every named frame has the same name as the kernel printed with `keepsyms=1`, and the same names come out when the names are taken off the frames first.
- The kernel option is tested only with a made-up kernel. It has not been run against a real kernel from a Kernel Debug Kit.
- A real dSYM made by `dsymutil` has not been tried. The tool reads the symbol table and the sections of the file, so it needs a dSYM that has both.
- The panics used came from macOS 26 on x86_64. Another macOS version may print the report differently; a panic without build ids is refused, not guessed.
- Only 64-bit x86_64 and arm64 Mach-O files are read.
