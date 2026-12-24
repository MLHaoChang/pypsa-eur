# Must-stay-on loads and storage: where the work stands (24 December 2026, 07:00 UTC)

Saved so that the session can be archived and woken. Nothing here is a PR: this branch only keeps work safe.

## What this branch holds

- The tip only adds these notes. **Its parent `83df74cc92` is the prepared head of #3277**; never merge the notes.
- `83df74cc92` = #3277 (`claude/storage-carry` @5466ece80f) with `f287ff3832` merged in by hand.
- `f287ff3832` = the prepared head of **#3270** (`claude/pocket-send-back` @4de004d61d + #3164 @4f0573906c + #3326 @b00a7b671f, which holds batches 11 to 24).
- `claude/link-charge-wip` has the newest state of E4-34/36.

## #3270 (engine revision 7): ready but for the join

- Waits for the finished reliability join (#3326 + #3337 + #3305, "join-c"); the merge lead sends the sha. Merge it, test, **push once**, then ask GK A2 (14) and the second pass (18) to renew (UX only if a text on a page changed), then send the head to the merge lead.
- Checked: 27,684 tests chosen by content pass on bac9e0f52c; on f287ff3832 the 8,624 tests of the files that use the changed code and the 34 QA drivers. Not finished: `prepush.sh`. Known red until batch 23 is in: `test_inactive_parts.py::test_every_solve_function_is_listed_and_its_module_installs`.
- For the reviewers: hours of a part of the hub count per stage (`critical_feeders.parts_in`, used in `eh_study._certify_block`); `sends_unlimited` now lists the periods it holds in and withholds the pass of those stages only; revision 7 marks what 3, 4 and 6 mark; `test_a_bound_under_the_goal_does_not_block_a_pass` (from #3264) uses must-take solar with outages in its profile, since a Store on an unsimulated bus gives no pass under #3270.

## #3277 (revision 8): after #3270

- Take #3270's final head in, run the wide tests by content, push once. GK A2 finds it right; the approval waits for the owner's go-ahead. The second pass is open.
- Tell the issue 04 session (`claude/outage-frequency`) every new head of `claude/storage-carry`; never rewrite that history.
- In the merge: the rule of #3326 (`_firm_grid_may_bind`) is asked only after `_may_have_passed`, or a damaged record raises.

## #3299 (E4-39, revision 9): pushed @19054d02

- GK A2 OK, UX OK; second pass has read it without asks, tests to come. **Lands only on a head with the final E4-27 and together with E4-32.** `PlanDraws._joint` in `claude/studies-draw-until-decided` @507846d61b counts the line in the loops: not to be written twice. A plain merge with #3230 has no conflict in `enough_draws.py` and turns the guided runs green for the wrong reason.
- Still to do there when #3164 comes in: `with_joint_line` calls `raise_upper_end` a second time, which overwrites a stage's `rare_outages` and `drawn_lole_ci`; `_stage_line` counts `draws_needed` with 10 instead of 30 and leaves out `at_least_h` and `roughly`; the text with both reasons moves into `_certify_block`. With a test on a staged site.
- Optional wording (UX): with both reasons, the second step reads "Raise the simulation runs per check to at least N as well."
- #3324 (E4-43) is stacked on it: tell its session about the new head.

## After that, in this order

1. **E4-34/36** (revision 15): merge the newest #3299, wide tests by content, table of the nine templates, `pr-texts/pr6.md`, two-axis review, mutants, PR.
2. **E4-45**: two must-stay-on buses joined by a two-way Link stop with "feeder tie is in two pockets".
3. Help merge #3279 (named random streams) after #3277 and #3299: the run-up streams get names too; the counted hours keep their outages bit for bit.
4. Lone full-year solves, one at a time, peak memory noted. Measured: microgrid 8 s, 1.0 GB; H2 49 s, 1.1; data centre 14 s, 1.2; staged data centre 29 min, 3.0; staged microgrid 76 min, 5.3; staged H2 106 min, 3.0. Open: ammonia, concentrator, hybrid.
5. **Issue 32, slice 2** (go given), with GK A2's conditions: per load a stated peak or energy is kept; one clock for all series; the weekdays of the series for tariffs and maintenance; interior point with crossover, or equal within 1e-6 on one staged year; the 52-week proof year also gets a run-up. The first PR that reads a saved project's year goes to Security (15), who has given its conditions.

## How to measure and test

- `measure/run1.sh <pb|su|jo> <templates>` and `measure/tab.py <before> <after>`: the nine templates, recommended pack, 2,000 draws, seed 0.
- Choose the wide tests by content, never by file name: `grep -lE "adequacy|eh_study|energy_hub|integrated_design|reliab|margin_loop|lole|coupling|harness_run|run_profile" tests/test_*.py`; in three parts about 1 h 50 min.
- `measure/loop-plans-plugin.py` logs each plan a loop judged, with and without #3299's line.
