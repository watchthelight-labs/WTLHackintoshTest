# Changelog

## Unreleased

- `display` `gamma` and `setmode` put the old gamma table and display mode back before they judge, and report FAIL instead of crashing when the display returns no table or no mode. `vtprobe` stops waiting when the video writer has failed (60 s at most) and prints the writer error, instead of spinning until the runner's timeout. Not compiled and not run on a Mac.
- `pwr.cpu` ends only the `yes` processes it started (it used `pkill yes`, which matches any process name that contains `yes`), and `pwr.cpu` and `sto.speed` clean up from a `trap`, so a timeout or Ctrl-C no longer leaves the load running or the 4 GB `~/.ft-speed.bin` behind. Run under bash with stand-ins for `powermetrics`, `dd` and `sudo`; not run on a Mac. Test in `tests/test_probes_load.py`.
- `tally` (used by the Metal, MPS, OpenCL, VideoToolbox and other multi-check probes) is Fail when the output has no `ok` line. Before, a probe that printed nothing, or only `refused` lines, or changed its format, with exit status 0 was a Pass with `0 ok, 0 bad`; this is what `docs/HOW-IT-WORKS.md` already said. Test in `tests/test_probes_tally.py`.
- `plat.panics` and `plat.corecapture` could not fail. They looked for `panic*`, but Intel macOS names the files `Kernel-<date>.panic`; the exit status of `find` was thrown away; and the value counted characters. They now match both `*.panic` and `panic*`, take the boot time as a date string, count file names, and report Error when `find` fails. `plat.crashes` and `rel.end` get the same exit status check and no longer fail when the user's `DiagnosticReports` folder does not exist. Run against fixture folders under bash; not run on a Mac. Tests in `tests/test_probes_files.py`.
- `guided`: the cleanup command of an item (closing the app that `prep` opened) runs in a `finally`, so Ctrl-C or an error in the dialog no longer leaves it open. Test in `tests/test_ft_guided.py`.
- A probe that runs into its timeout, or is stopped with Ctrl-C, takes everything it started with it: the shell now runs in its own process group, gets TERM (so that a `trap` can clean up) and then KILL. Before, only the shell died, and the `yes` loads of `pwr.cpu` kept every core busy. Not run on a Mac (tested with bash). Test in `tests/test_ft_sh.py`.
- `FT_PW` is passed only to the probe commands that run `SUDO`. Before, every probe saw it, including the scripts and programs built from the nvidia-macos-driver checkout. Test in `tests/test_ft_sh.py`; `bash tests/run.sh` runs all tests (no Mac needed).
- The guard wait gives up after `FT_GUARD_WAIT` seconds (default 900) and records the GUI, sound and pointer probes as Skipped instead of blocking for ever. A guard file only counts as clear with `result` pass and a `started_boot` equal to this boot.
- `diff.md` treats numbers as equal within a relative tolerance (probe key `tol`, default 0.10) and has a delta column. A run to run spread of a few percent no longer fills the diff.

## 0.1.0 (2026-10-19)

- First public version: 119 probes in 14 areas, eight compiled probes (Metal, MPS and Core Image, VideoToolbox, AVPlayer, screen and camera capture, display, audio), guided dialogs, `summary.md` and `diff.md` reports.
- Results go to `./results` or `--out` / `FT_OUT`.
- `req` on a probe makes it N/A when a tool it needs is missing (used for the nvidia-macos-driver test tools and the OpenCore log).
- Wi-Fi and Ethernet interfaces are found with `networksetup` instead of fixed names.
- `FT_GUARD_FILE` replaces a guard path that only existed on the test laptop.
