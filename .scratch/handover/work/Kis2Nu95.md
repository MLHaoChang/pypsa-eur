# Failed starts, losses, time-limited solves

Session `session_01G7qCumALoLRn49Kis2Nu95`, builder. Written 31 Dec 2026, 08:15Z.

## Tasks and branches

| Task | PR | Branch | Head |
|---|---|---|---|
| E4-40 failed starts | #3385, on hold | `claude/gensets-fail-to-start` | b7ff320f1b8513847b3278d53ec6e3056fb129cf (old model, must not land) |
| the same, new model | none yet | `claude/gensets-fail-to-start-wip` | 105a1f757d7a05969255a6014c03d25599bdda6a |
| E4-41 losses | #3404, on hold | `claude/losses-in-outage-simulation` | 6d5e293894e260bc92eb355b4cfe890be3a3a1d2 (must not land) |
| the same, joined with #3485 and #3331 | none yet | `claude/losses-in-outage-simulation-wip` | 36460498a4dd519c4fedc0016d17957fe01d28ec |
| E8-06 to E8-09 search loops | #3170 | `claude/reliability-search-loops` | 75164a76c8e37baf1a8333673e760d6512c166fe (conflicts with master) |
| E8-10 time-limited solves | none, waits for #3081 | `claude/time-limited-solves` | c1fc65fec2f29825369f40ab96a9abb061c6ed46 |
| Campus: joint choice decides | none, waits for #3216 | `claude/campus-joint-decides` | 8f51ad08c6e640052331ad8f1262d37867dcee57 |
| Campus: joint choice by default | none, after the one above | `claude/campus-joint-default` | f74596b84afec3e98ebd0f0f10b396d5b313863d |

The two `-wip` branches were pushed without the prepush check. Each has a draft PR text in `.scratch/<name>/pr-body.md`, still with old figures.

## The method for failed starts (GK A2's GO, 31 Dec; coordinator's decision 1a, 2a, 3a)

- **On top.** The stated outage rate holds every outage except failed starts. Failed starts are added. This replaces "the stated rate stays the total". Reason: NREL (TP-7A40-83132, 2023, pp. 17 to 20) states them separately. As a part of the rate, more failed starts gave fewer hours short.
- **Chance per start:** 0.94 % assumed when the field is empty (well kept sets, NREL 2023, p. 19). The goal must also hold at 1.88 % (Marqusee and Jenket 2020, table 3). Only an entered 0 switches failed starts off. An entered chance counts in both runs; asked GK A2 to confirm, no answer yet.
- **Repair after a failed start:** with assumed data the shorter of 37.3 h (NREL table A-2, all failures; no figure for failed starts alone was found) and the set's own repair time at that end of the range. An entered repair time counts for both.
- **Templates** keep the ranges of #3295. Its bad end (NERC) partly holds hours after failed starts; accepted, said beside the range.
- **Shown:** starts a year per generator, to compare with the site's log.
- **Second, small PR:** failures per RUNNING hour (1,100 h) and "poorly maintained" (1.65 %, 61 h running until failure, 37 h repair). 61 h is no repair time. Until then 1,100 h and 61 h stand on no page.

GK A2's tests 1 to 7 are in `tests/test_mc_set_starts.py` and `test_start_failures.py`. The running-hour figures of test 5 (1.90, 2.49, 0.035, 0.049 %) belong to the second PR.

## Done

- `-wip` for E4-40 stands on #3295 @290baf4841f07f7e607045dd4359ed8b4dbbf807, #3331 @49f0acfb467dd0b763f36708000f37d9e3ba0df5 and #3485.
- `-wip` for E4-41 also fixes stores in steps longer than 1 h, with a test. It still stands on the OLD model of failed starts.

## Measurements (highspy 1.16.1, the app's own path, goal 3 h/yr)

Script: `.scratch/gensets-fail-to-start/measure_template.py` on the `-wip` branch; copy it to `pypsa-gui/backend/tests/`, run it from `pypsa-gui/backend` with `PYTHONPATH=../..:.`, e.g. `python tests/measure_template.py eh_microgrid`.

Hours a year at the bad end, first look of 500 draws (the study stops there by itself), range over both ends:

| Template | #3295 alone | 0.13 % on top | 0.94 % on top | Verdict |
|---|---|---|---|---|
| microgrid | 14.9, from 1.95 | 16.9, from 1.95 | 19.8, from 1.95 | not decided in all three |
| data centre | 98.3, from 18.13 | 101.4, from 18.13 | 101.4, from 18.13 | missed in all three |

The two staged templates and the generic site are being measured.

## Tests

- E4-40 `-wip`: `test_mc_set_starts.py`, `test_start_failures.py`, `test_report_study_inputs_load.py` pass; frontend: two result panels (117 tests) and `tsc` pass. The wide run (about 390 backend files) has just started again.
- The join with #3295 before the new model: 203 of about 390 files run, 4 with a failure. One used a function that #3295 removed (fixed), one is #3295's own (`test_eh_front_stage`, fixed there, not pushed yet), two ran out of time on a busy machine (to be repeated).

## Next

1. Finish the wide run and the measurements. A template that is missed at 0.94 % but not at 0.13 % goes to the owner before landing.
2. Table old/new of all templates to the coordinator BEFORE the last push of #3385.
3. Join #3295's and #3331's last heads. Ask the merge lead for the engine revision and for the commit to join (18 and 19 are given away).
4. Prepush, push, PR text, then a fresh OK from GK A2, UX, second pass and Security on that head only.
5. Put E4-41 on top of it the same way, then the second small PR.
6. After that: #3170, E8-10, the two campus branches, E4-59, E4-53.

## Waiting for

- GK A2: does an entered chance replace the 1.88 % too?
- Last heads of #3295 (one more commit, a test file) and #3331; #3081 and #3216 on master.

## Files only I should change now

`services/adequacy/starts.py`, `start_failures.py`, `start_range.py`, `losses.py`, `lossy_run.py` and their tests.
