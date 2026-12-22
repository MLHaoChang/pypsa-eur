# Make the macOS build's test gate fit its time limit

Status: ready-for-agent
Type: task

`pypsa-gui/build-macos.sh:147` runs `pixi run gui-tests` without workers. The job in `.github/workflows/desktop-macos.yaml` stops after 240 minutes.

## Measured

- On 13 October the gate took 6,474 s (108 min) for 14,024 tests.
- The suite now has 59,476 tests, and their recorded times on CI's Linux runners add up to about 44,700 s, or 12.4 hours.
- The build has not run since 13 October, so the timeout is expected, not seen.

## Options

1. **Split the gate into sharded macOS jobs with `--num-shards`, and build once all are green (recommended).** Every test still runs on a Mac. The Free plan allows 5 macOS jobs at a time, so 5 shards with parallel workers is the ceiling; measure whether that fits.
2. Run the gate in one job with `-n auto`. This is the smallest change, but 12.4 hours over 3 workers is still over 4 hours on Linux timings.

Whichever is chosen, no test is skipped. `tests/test_local_mode_e2e.py` needs the built frontend, so the shard that runs it must build it first.

## Done when

- A manual run of the workflow finishes within its limit with the whole suite run.

Size: S to M. Risk: tests that fail only in parallel on macOS.

Source: `.scratch/performance-2026-12-22/README.md`.
