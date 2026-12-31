# Failed starts, losses, time-limited solves, campus joint choice

Session `session_01G7qCumALoLRn49Kis2Nu95`, builder. **Closed on the owner's order of 31 December 2026.** Written 12:30Z. #3385 and the rest go to session_01G7qCuivkC63sLKhvoffYqe; the campus branches to whoever the coordinator names.

## Open work

| Task | PR | Take this branch | Head | State |
|---|---|---|---|---|
| E4-40 failed starts | #3385 | `claude/gensets-fail-to-start-wip2` | 9c5c111f541d9830b6005d1303d791d3cf8ebbe4 | built and measured; no conflict with master 20b89ef8 |
| E4-41 losses | #3404 | `claude/losses-in-outage-simulation-wip` | 36460498a4dd519c4fedc0016d17957fe01d28ec | on the OLD counting of failed starts |
| E8-06 to E8-09, E8-30 to 32 search loops | #3170 | `claude/reliability-search-loops` | 75164a76c8e37baf1a8333673e760d6512c166fe | about 29 files in conflict with master |
| E8-10 time-limited solves | none | `claude/time-limited-solves` | c1fc65fec2f29825369f40ab96a9abb061c6ed46 | #3081 is on master now, so it can go on; about 20 files in conflict |
| E8-21, 22, 27 campus joint choice | none | `claude/campus-joint-decides` | 8f51ad08c6e640052331ad8f1262d37867dcee57 | #3216 and #3291 are on master now; about 10 files in conflict |
| joint choice by default | none | `claude/campus-joint-default` | f74596b84afec3e98ebd0f0f10b396d5b313863d | after the one above |

**No OK stands on any of these heads.** The heads of #3385 (b7ff320f) and #3404 (6d5e2938) on GitHub must not land. `claude/gensets-fail-to-start-wip` (without the 2) is out of date: it holds batch 86 with #3560, which is being reworked.

## #3385: next steps

1. Move the PR branch to `-wip2` (fast forward, no force push). It stands on #3656 @cf86fb68; join that PR's last head, then #3331's (@d4ade06c: conflicts in `mc.py`, `mc_zonal.py`, `outage_frequency.py`; the older head 49f0acfb is already in).
2. Ask the merge lead for the engine revision number (17 to 19 are given away) and for the commit to join.
3. Full backend and frontend suites, `prepush.sh`, new pictures (they show 0.13 %).
4. A fresh OK from GK A2, UX, second pass and Security, on the final head only.

**Method, agreed with GK A2 and the coordinator on 31 December:** failed starts come on top of the stated outage rate; 0.94 % assumed (NREL 2023), the goal must also hold at 1.88 %; an entered 0 switches them off; repair after a failed start with assumed data is the shorter of 37.3 h and the set's own; the ranges of #3656 stay. Full text, table of all templates and the measured files: `.scratch/gensets-fail-to-start/` on the branch (`pr-body.md` is also the text of #3385).

**Result:** no template's verdict changes, and none is missed at 0.94 % that isn't at 0.13 %. So no owner decision is due.

**Asked GK A2, no answer yet** (message of 11:35Z):
- Three changes that keep a study short: `range_certificate.case_limits`, `enough_draws._sharpen_last`, `starts.Run._struck_before`. In particular, whether the lower of two allowances may count.
- An ENTERED chance counts in both runs, so it replaces the 1.88 % too. Built that way.

**Open points**
- Microgrid and staged microgrid: the good end reached the goal before and is open now, on the safe side. `_sharpen_last` brings the allowance for rare failed starts down, but then the allowance for several units out at once (`PlanDraws._joint`) adds about 0.5 h/yr. So the text no longer names the hospital feeder, and it names failed starts where the goal block says `joint`. One test is red for that, on purpose: `test_energy_hub_critical_feeder.py::test_island_microgrid_is_not_decided_where_its_generators_may_not_start`.
- Staged microgrid: 25 minutes a study (4 before).
- Second small PR after it: failures per RUNNING hour (1,100 h) and "poorly maintained" (1.65 %, 61 h running, 37 h repair). GK A2's test figures, set out of service in percent: 1 set for 1: 24 h 1.90, 72 h 2.49; 2 sets, 1 needed: 24 h 0.035, 72 h 0.049; 4 sets, 3 needed: 24 h 0.069. The 1,100 h stand on no page before that.

## #3404
Bring it onto #3385's final state. The losses' ways go through `site_shortfall.draw`; `_run_zonal` and `_mixed_blocks` have new arguments (`once`, `starts_seen`); `joint_ends` works on `frozen`. Measure the templates again. `-wip` also fixes stores in steps longer than 1 h, with a test.

## The other branches
- **Time-limited solves:** `.scratch/time-limited-solves/handoff.md` and `pr-body.md` on the branch. Move `test_stopped_solve_not_served.py.txt` to `tests/`. Master now has `services/solver/stopped_solves.py`, which overlaps: check first. Then merge it into #3170.
- **Campus:** `Kis2Nu95/campus-joint-decides-pr-body.md` (PR text) and `Kis2Nu95/campus-joint-default-conditions.md` (ten conditions of GK app) beside this file. Plan and GK GridSpine's conditions: `.scratch/campus-joint-choice/plan.md` on `claude/campus-joint-choice`. Condition 8, the response time during the largest template's job, is not measured yet.
- **Second solve (E1-39 part 2, `claude/second-solve` @0cbd59cc49):** no work of mine is left there. Draft PR text with all measurements: `Kis2Nu95/second-solve-pr-body.md`. The solver's fault is not to be reported outside; the owner decides that.

## Not started
- **E4-59 (rank A), search loops leave out outages of feeders inside the site.** GK A2's rule: add the feeders' hours at their bad end before "met", at their good end before "missed". For "missed" use the larger of the two figures, not the sum. A feeder that the loop draws itself isn't added again. If the feeders alone reach the goal, stop at once and say so, with the remedy: a second feeder, or supply behind it. Otherwise size against the goal less the feeders' hours. Where the hours can't be worked out: "not decided". Interruptions the same way. Check first what `site_shortfall.py` on master already covers.
- **E4-53 (rank B):** the joint optimisation doesn't look for one-way connections; refuse them by name.

## Tests
- `-wip2`: 85 of 387 test files over the reliability code ran, 0 with a failure. The lists `test-files-run.txt` and `test-files-to-run.txt` are in `.scratch/gensets-fail-to-start/`. Run from `pypsa-gui/backend` with `PYTHONPATH=.:../..`: `python -m pytest -q -p no:cacheprovider <file>`.
- `test_energy_hub_critical_feeder.py` ran on the same engine code before the move to #3656: only the red test named above.
- Frontend: the two result panels (117 tests) and `tsc` pass. Full suite and `prepush.sh` not run.

highspy 1.16.1 was used (`pip install --target`), not the 1.14.0 of the container.
