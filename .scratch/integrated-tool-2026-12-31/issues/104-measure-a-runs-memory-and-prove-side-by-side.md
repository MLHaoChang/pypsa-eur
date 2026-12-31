# Measure a run's memory, and prove that side by side gives the same figures

Status: ready-for-agent
Blocked by: -
Size: 1 PR, about 400 lines, new files only
Can start before the new pages: yes, now

Owner, 31 December 2026: quick scenarios, a tree, all calculated together, compared. Facts: `../scenarios-together.md` (master 20b89ef806). Builder track: **Scenarios together**. Led by: planning lead. Reviewed by: GK A2, GK app, SP18.

## What

Two things nobody has measured (`.scratch/performance-2026-12-22/README.md:176`), and everything else here rests on them.

- **Memory and time of one run**, per template, on a week and on the full year, with one stage and several: peak memory, time to build the model, time in the solver, with 1, 2 and 4 solver threads. In the same runs as task 85's PR 1 and task 94 (one table, one machine).
- **Side by side is the same as one after the other.** New `tests/test_side_by_side_same_figures.py`: four different small projects through the queue with the setting at 1 and at 4, with the real solver; sizes, cost and missed load equal to the last stored digit. Then the same for the kinds the queue carries (campus study, investment-case steps, bundle forks). In the long-run lane.

## Files

New: the test, a script beside task 85's, `../research/memory-per-run.md`.

## Done when

- The table replaces the estimates in `../scenarios-together.md`, section 2, and says how much memory to keep free per run and how many solver threads a run gets.
- The test is green, or every difference is filed with its cause before task 106 starts.

## Not in it

Any change to the queue.

## How many runs at once: figures for the first setting (GK A2, 31 December 16:08Z, with #3673)

| Run | Count |
|---|---|
| Weeks in stages, or one stage over a full year, without start/stop checks | 1 GB (highest measured 0.69 GB) |
| Each helper process of a run with start/stop checks (ammonia, concentrator) | + 0.4 GB (4 cores, 3 helpers, all processes: ammonia 1.4 GB, concentrator 1.6 GB) |
| Full year in stages (concentrator: 2.6 GB, 38 minutes, one process) | 3 GB, and alone until the figure with helpers is there |
| App and system | 4 GB |

- [ ] **The helpers are shared between the runs.** `process_uc.check_workers` counts all cores less one for each run and doesn't know of other runs: four runs on 4 cores can open 12 helpers. Limiting only the number of runs is not enough. (Also for task 106.)
- [ ] Still to measure, doesn't block a careful first setting: full year of the other staged templates; 2 and 4 solver threads for ammonia and concentrator.
