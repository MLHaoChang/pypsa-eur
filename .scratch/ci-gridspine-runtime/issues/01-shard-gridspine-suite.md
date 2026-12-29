# 01 Shard the Gridspine CI suite

Status: done (#3417)

## Problem

The `Gridspine` job (`.github/workflows/test.yaml`, `gridspine-tests`) runs the whole of `tests/gridspine` on one runner. On 2026-12-09 it took about 44 minutes of test time (2615 s), and was cancelled twice at 99 % by its 45-minute `timeout-minutes`, with no failures (#2460, jobs on `ac28365e` and `021afbd8`). Green runs on 2026-12-05 to 2026-12-08 took 27 to 35 minutes, so the suite or the runners have grown.

The cap was raised to 60 minutes as a stopgap. That keeps the job inside budget, but every gridspine PR still waits about 45 minutes for one job.

The slowest files on that run (seconds): `test_producer_year.py` 341, `test_year_study.py` 324, `test_frequency_cuts.py` 148, `test_campus_milp.py` 120, `test_excel_workbook.py` 115, `test_frequency_events.py` 110.

## Acceptance criteria

- The gridspine suite runs as a sharded matrix (as "GUI backend shard N/8" does) or under pytest-xdist, so the job's wall time is well under 30 minutes.
- Every test still runs on every gridspine PR: no file is skipped or moved to a nightly job.
- The `timeout-minutes` cap per shard is back below the observed time plus a margin.

## Comments

2026-12-22, performance review: over 6 runs from 19 to 22 December the test step took a median of 36 min and at most 48.5 min, against the 60-minute cap. The suite collects 8,007 tests. Pack its shards by time, not by test count (`.scratch/performance-2026-12-22/issues/01-pack-shards-by-duration.md`).

2026-12-25, builder. Measured from the job logs of five green runs (24-25 December, 10,002 to 10,388 test lines): test time 2,082 / 2,109 / 2,380 / 3,193 / 3,458 s (35 to 58 min). Slowest files on the slowest run: `test_producer_year.py` 186 s, `test_year_study.py` 173 s, `test_frequency_cuts.py` 101 s, `test_campus_milp.py` 96 s, `test_excel_workbook.py` 89 s. Local run of the whole suite with `-n 4 --dist loadfile` on a 4-core, 16 GB machine: 10,001 passed, 2 skipped, 1,193 s for 4,515 s of per-test time, at most about 2.5 GB of memory in use.

2026-12-29, builder. Implemented as two shards (#3417): packed by `tests/gridspine/shard_times.json` with the GUI backend's shard plugin, each under `-n 4 --dist loadfile` (`auto` started only 2 workers on the runners, and a shard then took 29 min), capped at 40 min. With 4 workers the shards took 24.5 and 20.3 min (run 52472736898). "Gridspine" is now the job that sums them up and checks that every test file ran in exactly one. Newer times before the change: 46 to 98 min (median 68) over 10 green runs of 28-29 December. Refresh the times file with `pypsa-gui/backend/tools/refresh_shard_times.py --suite gridspine`.
