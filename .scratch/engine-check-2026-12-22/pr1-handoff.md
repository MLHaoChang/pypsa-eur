<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: PR 1 of the sizing loop (E8-01 to E8-04)

Delete this file and `pr1-body-draft.md` before the PR opens. No PR exists yet; the branch is pushed.

## Done

- C1 to C9, the C6 reader table (in `pr1-body-draft.md`), release note, issue files E8-01 to E8-05, E8-11, E8-12.
- mp-code-review, both axes. Fixed: a set capacity (`p_nom_set`) now holds its connection schedule; a damaged old pick
  reads unknown; an existing transformer needs no sizes entered; an old pick where standing capacity covers the need
  reads out of date. Left as they are: reading "assumed" from the source text in `routers/compare.py`, the repeated
  basis words in `_who` / `_label_uc` / `run_sizing_loop`, the repeated size keys in `chosen_sheet._NOT_THE_LINK`.
- UX (63)'s texts A to F, built in the last commit. The backend writes full sentences; new row keys `cost_note` and
  `grid_code_warnings`; `stale_reason` is now `state_reason`. `reduce` is not a field on the form, so UX's "turn on ..."
  sentence is left out: tell UX. The refusal also links to the "Transformer sizes" field.
- GK A2 (7) had no objection to the three points beyond C1 to C9, from the description only. Its extra test is
  `test_a_schedule_holds_in_every_hour_of_a_run_on_a_set_capacity`. E8-12 has rank A, as it asked.
- #3059: its test passes on this fix (run before the last commit). The other feedback files pass on a trial merge once
  its `run_queued` resolves the later checks on an untagged copy of the network; its builder has made that change
  (c48bbc5c on `claude/dc32-feedback-frozen-cost-test`; not run on a trial merge) and holds it until PR 1 is on master.
  Message session_01G7qCumLuZ17r3wJXkyysNH then, or before if `project_inputs` or the `rating_assumed` line changes.

Last run, on the last commit's code: 273 passed (campus_control_settings_sheet, sizing_loop, sizing_loop_runner,
intent_table, bess_requirement_pr2); 93 frontend tests; `tsc` clean.

## Left

1. Shots. The first PNGs showed the old texts and are deleted: take new ones. `shots/shoot.mjs` works (component harness) but its
   mock rows need the new keys. UX wants, Expert, light: the table with A1 and A2, the refusal, the sheet with D and
   with F; one of them dark; one in Guided if the comparison opens there, else name the flag that hides it.
2. `scripts/coord/affected-tests.py --jobs 4` (161 files; neither run was finished, no failure in the files that ran),
   then `--shuffle`. `test_intent_comparison_endpoint.py` was edited and not run since. Commit the summary.
   The full backend suite: 8 CI shards of 19 to 62 min each, so left to the PR's CI.
3. `scripts/coord/mutants.py`, not run yet, best in separate worktrees at the same time and with no other load:
   sizing_loop.py and sizing_loop_runner.py (their own test files), energization.py (test_sizing_loop_runner.py),
   chosen_sheet.py and campus_electrical_service.py (test_campus_control_settings_sheet.py), intent_table.py
   (test_intent_table.py), routers/compare.py (test_intent_comparison_dc_template.py).
4. `scripts/coord/prepush.sh`; fill `@@TESTED@@` and `@@SESSION@@` in the body; open the PR; reviews by GK A2 (8) (the
   coordinator names it), UX (63) and the second pass.

## Then

PR 2, LOOP-SIZE-DOWN-1: the plan is in the Comments of issue E8-05. E8-11 and E8-12 go to the coordinator for a decision.
