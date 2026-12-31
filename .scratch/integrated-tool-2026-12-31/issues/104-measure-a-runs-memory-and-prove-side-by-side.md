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
