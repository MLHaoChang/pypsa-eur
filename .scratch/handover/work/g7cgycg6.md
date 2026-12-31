# Builder, full year: session_01G7qCun31ocX4yUg7cgycg6

State at 2026-12-31 09:30 CET. Runs are still going; this note is rewritten at each step's end.

## Tasks
- Task 85 PR 1 (run times of every template over a full year) and task 94 (the three ways to plan the years): one script, one table. Measurement only, no product code. No PR yet.
- Branch `claude/full-year-measure`, head 4aef89c4ffdb51851bad2b811438b41e9b7791bc (from master 01dbd662b).

## Done
- Harness `.scratch/full-year/measure_full_year.py`: one case per process; creates the project from its template through the app's route, optionally makes the year, runs the plan with the exact check (`run_simulation`) and the whole integrated run (`job.execute`), writes time, memory, sizes, cost, verdict as JSON.
- Raw results so far: `.scratch/full-year/results/*.json` on the branch.

## How to run
Copy the harness to `pypsa-gui/backend/tests/test_zz_full_year_tmp.py` (never commit that copy), then from `pypsa-gui/backend`:
`FY_TID=<template> FY_MODE=today|year_tiled|year_season|year FY_OUT=<dir> [FY_STEPS=plan] [FY_UC=binary|linearised] [FY_MIP_GAP=..] [FY_MIP_LIMIT=s] [FY_CHECK_WEEKS=all] [FY_CFG=solve_strategy=myopic,lf_aggregate_future=true,lf_k_periods=8] [FY_TAG=x] python -m pytest tests/test_zz_full_year_tmp.py -x -q -p no:cacheprovider`
`case.sh`, `queue.sh` and `q*.txt` beside the harness are the queue as run.
`year_tiled` repeats the template's week to 8,760 hours of weight 1 (no seasons: it measures time, the result must stay the same). `year_season` adds stand-in seasons (not data). `year` is the concentrator's own year build.

## Measurements so far
Machine: 4 cores, 15 GB, no swap; up to five runs shared it, so times are upper bounds.

| Template | Hours | Step | Time | Peak memory | Result |
|---|---|---|---|---|---|
| Microgrid | 168 | plan | 3.7 s | 0.6 GB | battery 6.0 MW, cost 3,642,289 |
| Microgrid | 8,760 repeated | plan | 77 s | 1.5 GB | battery 6.0 MW, cost 3,633,353 |
| Microgrid | 8,760 stand-in seasons | plan | 61 s | 1.5 GB | battery 5.57 MW, cost 5,024,143 |
| Data centre | 168 | plan | 2.7 s | 0.6 GB | gensets 36.67 MW, cost 48,127,671 |
| Data centre | 8,760 repeated | plan | 12.8 s | 1.3 GB | gensets 36.67 MW, cost 48,126,949 |
| Data centre in stages | 3 x 168 | plan | 13 s | 0.6 GB | cost 470,630,806 |
| Own site | 3 x 168 | plan | 12 s | 0.6 GB | cost 84,026,618 |
| Hydrogen hub | 168 | plan | 2.9 s | 0.6 GB | cost 6,461,640 |
| Ammonia | 3 x 168 | plan 14 s + exact check 76 s | 90 s | 0.65 GB | cost 124,500,486; check flags 2030 (+383 % in the week) |
| Ammonia | 3 x 8,760 repeated | plan without starts 1,727 s + check of 4 weeks a period 226 s | 1,955 s | 3.4 GB | cost 123,654,160; flagged 2027 (+30 to +76 %) and 2030 (+250 %) |
| Concentrator | 3 x 1,030 (today) | plan without starts 39 s + check 81 s | 121 s | 0.84 GB | cost 185,374,833; not flagged (at most +1.56 %) |

Whole integrated run (still running, so no end figures yet):
- Microgrid, week: search of 80 sets took 3,184 s; the confirmation after it is past 30 minutes.
- Data centre, week: search of 65 sets took 4,624 s; in confirmation.
- Data centre, year: baseline 64 s; the search could afford 16 of 65 sets inside its own 8-hour budget and took 3,741 s; in the grid checks; 4.6 GB and growing.
- Microgrid, year: killed by the kernel for memory while five runs shared the machine; to be run again.

## Findings not on GitHub yet
- The reliability draws are sized per modelled hour (`reliability.py:48`, 20,000 draws of a week a batch): a year is about 52 times the work per candidate set, so the search, not the plan, decides whether a year stays under 24 hours.
- The integrated run does not make the exact check of starts and stops (`uc_check=False`).
- On master a plan with process units on a year or on the concentrator's window is solved without starts and checked in sampled weeks; on a week it is linearised. PR #3416 plans with real starts except on the full year.
- Task 94: the data centre in stages refuses "myopic" in every form: "island constraints run on the plain solve only".

## Next
Queue running: the three ways on every staged template (week), real starts on week and year for ammonia and the concentrator, the check of all 52 weeks, then the other templates' year and whole runs. First two templates' figures go to the coordinator when their whole runs end.

## Unpublished
Nothing but runs in progress (results in the session's scratchpad until each ends).

## Files only I change now
`.scratch/full-year/**`
