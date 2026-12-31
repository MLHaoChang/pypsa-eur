# Hand-over of #3324 (E4-43, first part), 31 December 2026

Branch `claude/fuel-tank-runs-empty-join`, no PR. It is #3324's head e07d81ad plus:

1. merge of #3567 (16b4afdb, holds #3368 and #3378), with #3567's words ("Reliability goal reached, if the fuel lasts through every outage");
2. merge of #3352 (342a9c25, holds #3468 @37b1d541), clean;
3. one new rule and its tests, see below.

It fast-forwards #3324. #3324's own diff: `git diff $(git merge-tree --write-tree 16b4afdb 342a9c2558 | head -1) HEAD`.

## New for the reviewers since e07d81ad

- **Charging behind a shut connection** (`mc.py::_behind`): units on the fuel tank do not charge a battery there. That charging (E4-38) does not count fuel, so the tank's level would be too high. Supply that is not on the tank still charges. The shortfall can be too high, never too low. GK A2 and the second pass have not seen it.
- The words of #3567 in `chapters.ts`, `eh_review.py`, `range_text.py`, `verdict_line_cases.json`. UX and GK A2 ask to see the renamed places.

State of the reviews on e07d81ad: UX OK, GK A2 OK (with the condition below). The second pass had read 89f52ceb without a finding. Security has not answered. All four have to read the new head.

## Checks on this branch (HiGHS 1.16.1; an environment with 1.14 gives other plans)

- Pre-push check: pass. All 14,774 interface tests: pass.
- Backend: all 303 files of the list passed with the merge of #3567. With #3352 on top, 206 of 358 had passed at the time of this note, none failed; the rest was still running.
- Faults put in by hand for the new rule: 3 of 3 caught (`test_a_unit_on_the_tank_fills_no_battery_behind_a_shut_connection`).

## Open

1. Join #3314, #3328 and #3331, which land first. Trial merges: #3314 clashes in `mc.py`, #3328 and #3331 also in `mc_zonal.py`. The count of interruptions has to see the hours in which the tank is empty; test that by hand.
2. Bring the PR text up to date: the joins, the rule above, the checks. In it the quoted words are still those before #3567.
3. Then one push, the four reviews, and the head to the merge lead.
4. `src/pages/Results.sourcePill.test.tsx` ("keeps 'not run yet' …") can fail under full load and passes alone; the PR does not touch it.

## For the next part (a tank can be entered)

- **GK A2's condition:** every draw starts with a full tank at the same hour. Where the units on the tank run every day, all draws show one point of the delivery cycle: a hand case gives 0 h/yr where the same year in order gives 363. It has to be fixed before a tank can be entered. Cases and a tried repair: `.scratch/engine-check-2026-12-22/issues/e4-43-fuel-tank-never-runs-empty.md`.
- Parked, without a PR: `claude/fuel-tank-in-simulation` @f98abd2d (part 2, with the owner's FUEL-TANK-2, FUEL-TANK-3 and FUEL-DELIVERY-1) and `claude/gas-tank-on-site` @3fc32e82 (price curve only; builds on #3390). Both use engine revisions (21, 22) that now belong to other PRs, so they need new numbers. Part 2 still holds four full-size pictures, which the merge of #3352 replaces.
