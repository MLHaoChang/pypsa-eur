# Pack the GUI backend CI shards by measured time

Status: ready-for-agent; partly done (#3065), checked 2026-12-30; left: Tests are now split by measured time, but the required check over 10 runs that the slowest group is within 15 percent is not recorded.
Type: task

`tests/_shard.py` gives each of the 8 shards about the same number of tests. Test times differ widely, so the slowest shard takes far longer than the average: a median of 78 min against 50 over 62 runs. That shard decides when the "GUI backend" check finishes.

## Measured

Simulated on 8 runs with recorded per-file times. Each run was packed with times from the other seven, so it never used its own.

| | Slowest shard, median |
| --- | --- |
| As recorded | 74 min |
| With #3051's fix alone | 70 min |
| With #3051 and packing by time | 51 min |

## What to do

1. Commit a small file of seconds per test file, made from the JUnit reports CI already uploads, with a script that refreshes it.
2. Pack by those seconds. A file that is not in the list gets an estimate from its test count, so a new file always runs.
3. Consider running a shard's longest files first, so the two workers finish together.

## Done when

- Every collected test still lands in exactly one shard (`tests/test_shard_plugin.py` stays as strict as it is).
- An out-of-date or missing times file changes the balance only, never which tests run.
- Over 10 runs, the slowest shard is within 15% of the average.

Size: S. Risk: low. Moving files between shards can expose tests that depend on order; those are real bugs to fix.

Source: `.scratch/performance-2026-12-22/README.md`.
