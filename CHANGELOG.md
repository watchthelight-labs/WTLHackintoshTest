# Changelog

## Unreleased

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
