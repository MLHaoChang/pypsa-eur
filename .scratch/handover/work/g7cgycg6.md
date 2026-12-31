# Builder, full year: session_01G7qCun31ocX4yUg7cgycg6 (closed at the wrap-up, 31 December 2026)

## Tasks
- Task 85 PR 1 (run times of every template over a full year) and task 94 (the three ways to plan the years). Measurement only, no product code, **no PR opened**. Task 85 goes to session_01G7qCuivkC63sLKhvoffYqe.
- Branch `claude/full-year-measure`, head c0cd154eb2c54af5fa390ad80d7d167b30dfa8b1 (from master 01dbd662b). Everything is pushed; nothing runs any more.

## Where it all is (on that branch)
- `.scratch/full-year/README.md`: every measured figure, in four tables (plan week against year; the whole integrated run; full year against real starts; the three ways), what was not run, and the successor's first steps.
- `.scratch/full-year/cheaper-reliability-year.md`: three ways to make the reliability year cheap without changing the answer, each with what must be proven. No code.
- `.scratch/full-year/measure_full_year.py`: the harness (its first lines say how to run it); `results/*.json` raw; `q*.txt`, `case.sh`, `queue.sh`, `watchdog.sh` the queue as it ran; `table.py` prints rows from the results.

## Full year against real starts, every figure (4 cores, 15 GB, runs side by side: upper bounds)
| Case | Method | Time | Memory | Cost | Exact check |
|---|---|---|---|---|---|
| Ammonia, week | linearised (today) | 14 s + check 76 s | 0.65 GB | 124,500,486 | flags 2030 (+383 % in the week) |
| Ammonia, week | real starts | 9 min, optimal | 1.9 GB | 126,541,229 (+1.6 %) | is the plan |
| Ammonia, year | without starts + 4 weeks a period | 29 min + 4 min | 3.4 GB | 123,654,160 | flags 2027 (+30 to +76 %), 2030 (+250 %) |
| Ammonia, year | real starts | killed for memory after 7 min | more than about 5 GB | - | - |
| Concentrator, window | without starts + 2 weeks a period | 39 s + 81 s | 0.84 GB | 185,374,833 | not flagged (at most +1.56 %) |
| Concentrator, window | real starts | 1 hour limit, not proven optimal | 3.8 GB | 186,309,390 (+0.5 %) | is the plan |
| Concentrator, year | without starts + 4 weeks a period | 46 min + 3 min | 4.5 GB | 191,328,311 | flags 2027: +9.8 % in the week of 15 January (cut hours) |
| Concentrator, year | real starts | killed for memory after 65 min, no plan | more than 6.8 GB | - | - |

Answer so far: on this machine the full year and real starts in one solve did not fit for either site. The year without starts solves in under an hour, and its check flags both sites. The way in between (all 52 weeks checked, `FY_CHECK_WEEKS=all`) is prepared and not run.

## Other findings
- The reliability search decides the whole run, not the plan: microgrid on the week 3 h 21 min (search 3 h 14 min); data centre on the year 1 h 34 min, but its search was cut to 16 of 70 sets by the run's own 8-hour budget and reads "undecided". Uncut it reached 24 of 70 sets in 63 minutes (first of five passes) before it was killed for memory.
- Plans on the year: one period about a minute; three periods together 30 to 60 minutes and 3 to 4.5 GB.
- Task 94: the data centre in stages, the microgrid in stages and the own site refuse "myopic" (island constraints). Hydrogen hub in stages on the year: all together 56 min, myopic 5.7 min with the same build, look ahead 8.5 % dearer. The concentrator's myopic horizon cost is 1.0 % below "all together": not explained, settle before the table goes to the owner.

## Checks not run
No test, no mutant run, no code review, no reviewer verdict: there is no product code. Pre-push check passed on the harness commits that ran it. Not run at all: see "Not run" in the README (whole runs of most templates, year plans of three staged templates, linearised year, 52-week check, real starts on the year to an end, the long case). `research/three-ways-measured.md` of task 94 was not written; its content so far is table 4 of the README.

## A successor does first
1. Read the README's last section. Decide the reliability year first (way 1 of `cheaper-reliability-year.md`).
2. Run the year with real starts for each process site alone on 32 GB or more; run nothing beside it (four runs were lost here to the kernel's memory kill).
3. To run the harness: copy it to `pypsa-gui/backend/tests/test_zz_full_year_tmp.py`, never commit that copy.

## Unpublished
Nothing.
