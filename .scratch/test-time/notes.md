# TEST-TIME-1: notes (make the full test faster without losing a check)

Status: ready-for-agent
Stopped on 2026-12-30 by the coordinator after PR 1 (the three idle waits). Resumes after
4 January 17:00 UTC, when the coordinator wakes the session.

## PR 1: three idle waits (branch claude/test-time-idle-waits)

`settle()` (tests/test_harness_runner.py) waits 120 s for a step that only its next tick settles,
and ignores that the wait failed. CI before: the three cost 124 to 131 s each, about 370 s of
worker time. The later tests use `go_quickly` with a 120 s bound.

Faults, each run on the old and the new tests (all caught by both, except as said):
loop started again on takeover; lost loop started again; lost loop booked completed; lost loop
settled as met; lost step's solves released; takeover never polls the loop; report: lost job read
as done; failed step marked completed; report stage marked passed; `RunSends.close` does nothing;
run never settles (old tests hang past 560 s, new ones fail at the limit; loop and report).
Not caught, old or new: the report failure leaving the run `running` instead of `needs_user`
(`settle_record` in harness/run_report.py), which the three b1c cases do not see.

## Left to do, largest first

1. Four test workers. `-n auto` counts 2 physical cores on the 4-vCPU runner. Branch
   claude/test-time-four-workers (2fe35b3e) sets `-n 4`; trial run 52663640873 passed all 8 shards:
   job times 39 to 77 min, longest 77 (recent full runs: longest 93, 86, 79). A smaller gain than
   hoped until 2 is done. Workflow file: GK merge rules, Security and second pass 19 must be OK.
2. Split tests/test_built_rings.py (about 2680 s in one file, which would cap a shard with four
   workers). tests/test_line_losses.py imports `_random` from it.
3. Refresh shard_times.json (tools/refresh_shard_times.py): shard totals ran 5886 to 10677
   worker-seconds, balanced about 8100.
4. Leading files: test_microgrid_gfm_demo (one test 870 to 1520 s), the engine_chain tests
   (230 to 340 s each). Not yet profiled: shipped campus, grid checks, campus electrical
   service, harmonics, typed transformer impedance.
5. `settle()` ignores the result of its `wait_until`: any other test can lose 120 s silently.
   List the tests over 100 s on CI to find them (engine GK's suggestion).

Each of 1 to 3 needs its plan sent to GK merge rules first.

## Findings in the app (not changed; users wait for these too)

One campus run in the engine-chain test (local profile):
- pandapower `runpp` called 4183 times (98 s); 1070 calls repeat an identical input (27 s;
  1008 of them inside `invest_campus`, 25 of its 49 s of load flow). The comparison ignored
  warm-start tables.
- `network.nc` read 48 times for 3 distinct contents (8 s).
Across the first two tests: 107 imports of 12 distinct files (15 s); 23 solves, 6 repeats (14 s).
Test side, from reading the code only: the gfm demo's `_frequency_check` calls
`island_frequency_campus` without `workers=`, so it runs serially; the app passes them.
