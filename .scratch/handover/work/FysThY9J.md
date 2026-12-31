# State note: Shapes builder, second half

> 31 December, coordinator: shapes 10, 12 and 08 are given to CODEX-A as CX-067, CX-068, CX-069. The harness rule "one builder at a time" is lifted for `harness/catalogue_tools/shapes.py` and `shapes/source.py` only, because these packages stand on the open changes. Shape 12 comes before issues 37 and 39.

- Role: builder, package A1 "shared shapes", tasks 05, 08, 10, 12 of `.scratch/integrated-tool-2026-12-31/`. Session session_01G7qCujQaFLPXuZFysThY9J. Written 2026-12-31 10:00Z.

## Tasks and PRs

| Task | State | Branch | Head |
|---|---|---|---|
| 05 years, growth, loads per stage, judged years | PR #3608, approved, lands in one batch with #3607 | `claude/shape-years` | 624492bf5a84e903675bad0e703e513244725b93 |
| 10 need, product, goal | not started; waits for #3607 on master (and #3583, which is on master) | planned `claude/shape-need-goal` | - |
| 08 time step | not started; waits for #3602 on master | planned `claude/shape-time-step` | - |
| 12 one result record | not started; waits for 05, 10, issue 37 slice 3 and issue 39 PR 1 | planned `claude/shape-result-record` | - |

## Done

- Plan of the four tasks: `.scratch/shapes-second-half/plan.md` on `claude/shape-years`. GO from the planning lead, GK A2, second pass (18), Security and GK GridSpine (task 12), each with conditions (below).
- #3608: `services/shapes/years.py`, `tests/test_shape_years.py` (58 tests), "years" in `harness/catalogue_tools/shapes.py`, release note. Verdicts on the PR: GK OK, SECOND PASS OK, SECURITY OK, all @624492bf. Merge lead: do not push to #3608; git joins it with #3607 @abb8749a in the batch.

## Unpublished

Nothing. Working tree clean, branch pushed.

## Next step, and what I wait for

1. #3607 and #3608 land. Then the task file 05 gets `Status: done (#3608)` (it was not on master when the PR opened).
2. Task 10 on master with #3607: `services/shapes/need.py` with `KIND` and `read(source, *, offset, only)`; `integrated_design/goal.py` gets one function that only groups today's targets by need; the stored `design_goal` keeps its format.
3. Task 08 after #3602: reuse #3602's averaging function, no second one.
4. Task 12 last.

## Conditions from the plan answers that are not in a PR yet

- Task 10 (planning lead, GK A2, second pass, Security, coordinator):
  - a need without a target reads "not set", never "reached";
  - a target whose load was deleted is shown, never dropped;
  - targets of the whole site (CO2, renewable share, export, budget) get a group "site";
  - a product's goal (share delivered) stays apart from the hours goal;
  - the sources of the critical load (bus mark, study setting, island file) are shown where they differ;
  - LOAD-SPLIT-1, per load and year: must stay on, can wait (how long), can switch off, order of switching off, and apart from that what may shift for money; what no store holds is named;
  - the data centre's `critical_share` is a share of the whole facility load, used or not used (`dc_load_profile.py`, about lines 375 to 383), never a share of IT;
  - products and units are looked up by name with a dictionary; no card: the goal card is issue 40 "set the goal in chat".
- Task 08 (GK A2, second pass, Security, planning lead, coordinator):
  - averages weighted by the duration of a step only, not by how often it counts in the year;
  - no step crosses a period; a step partly without values stays marked;
  - `state_of_charge_set` and `e_set` are moments and never averaged; ramp limits and minimum up and down times are converted or refused by name;
  - the original stays, going back is exact, the highest load is read from the original;
  - which study reads the original hours is proven per study by a test that watches it read;
  - a changed step puts results and frequency cuts out of date;
  - old against new also with NaN, repeated and unsorted times, a time zone on one side, zero, negative and NaN hours;
  - no second copy of all originals in memory;
  - tell session_01G7qCumVcRs33J6ryNkGXpM before touching `snapshot_index.py` or `user_timeseries.py`;
  - a path that still takes a step's first hour after #3602 is named with file and line for task 25.
- Task 12 (GK GridSpine, planning lead, GK A2, second pass, Security):
  - a view through `integrated_design/store.read`, with its five states and `because` as they are; no lenient reader, and the stored result's schema is not changed here;
  - verdict, outcome of the upgrade and compliance stand side by side, none derived from another;
  - each grid check whole, and only for `Compliance.design`; `assumed=None` is "not known";
  - loadings only from the value and upper limit of the loading checks, else absent with the reason;
  - engine, version and status per step and the pinned grid code from the stored result, never from today's code;
  - "out of date" is worked out at each read and never stored; every figure names its run; "not decided" with range and reason; words from `integrated_design/words.py`;
  - tests: each part of a stored result removed once (none may read as passed), an open check, a check not run, another schema version, and one that fails when `Result`, `Check` or `Compliance` gains a field the record does not map;
  - the answer stays under 1 MB.

## Measurements and local tests

- `cd pypsa-gui/backend && python -m pytest tests/test_shape_years.py tests/test_shapes.py -p no:cacheprovider`: all pass on 624492bf (58 in the first file).
- `scripts/coord/prepush.sh` on 624492bf: PASS; the random-order step was cut at 600 s without a failure.
- `python scripts/coord/mutants.py pypsa-gui/backend/services/shapes/years.py pypsa-gui/backend/tests/test_shape_years.py` on 80c10ec8: 49 killed, 7 survived; tests were added for five, two are equivalent (PR text). Not run again after the loads function was rewritten.
- Reading the shape on three stages of 8,760 hours with 400 load series and 1,600 single-value loads: 0.93 s, answer about 17 kB. 2,000 loads of 1,000 energy types: about 2 s.
- On master, not mine: `services/adequacy/demand.lp_demand_frame` takes about 75 s for that first site when growth factors are set (told to GK A2).
- Not run: the `mp-code-review` pass on #3608 (said in the PR text).

## Files only I should change at the moment

`pypsa-gui/backend/services/shapes/years.py`, `pypsa-gui/backend/tests/test_shape_years.py`. From task 10 on also `services/shapes/need.py`, `time_step.py`, `result.py`. In `harness/catalogue_tools/shapes.py` both shape sessions add one entry and one sentence each; whoever merges later keeps both.
