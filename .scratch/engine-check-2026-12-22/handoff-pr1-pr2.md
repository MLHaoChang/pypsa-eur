<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: sizing loop PR 1 (E8-01 to E8-04) and PR 2 (E8-11, E8-12)

Delete this file and `pr1-body-draft.md` before PR 2 opens. Both are only on PR 2's branch, so PR 1 can open as it is.

## PR 1: branch `claude/sizing-loop-transformer-cost`, pushed, no PR, no OKs

Done in this session:
- No conflict: master 05ac647b is the merge base.
- Fixed: the refusal "None of the transformer sizes ..." came with the prefix "The comparison cannot run:", so the form never showed its link to the field. New `TransformerSizesRefusal`; a test goes through the route.
- New shots, seven `.small` files, light, dark and Guided (the comparison opens there). `shoot.mjs` runs clean.
- Mutants, `sizing_loop.py`: 24, 20 killed, 4 survived. Two only move a 1e-9 tolerance (line 269). The other two dropped `round` and `cuts` from the final row (line 333); a check for both was added after the run and passes, the mutants were not run again.

Left:
1. Affected tests: 23 of 161 files had finished, all passed; the run died with the session. Run `scripts/coord/affected-tests.py --jobs 3` in a separate worktree with `pypsa-gui/frontend/node_modules` linked in (without it the parity test skips one test), about 45 min; then `--shuffle`. Commit the summary.
2. Mutants, with full repo paths for the target: `python3 scripts/coord/mutants.py pypsa-gui/backend/services/adequacy/sizing_loop_runner.py pypsa-gui/backend/tests/test_sizing_loop_runner.py`; energization.py (test_sizing_loop_runner.py); chosen_sheet.py and campus_electrical_service.py (test_campus_control_settings_sheet.py); intent_table.py (test_intent_table.py); routers/compare.py (test_intent_comparison_dc_template.py).
3. `scripts/coord/prepush.sh`, not run yet. Fill `@@TESTED@@` in `pr1-body-draft.md`, put the new session's id in it, open the PR, ask for the reviews (Security for C7).
4. Tell UX: `reduce` is not a field on the form, so the "turn on ..." sentence is left out.

## PR 2: branch `claude/schedule-limits-extendable-link`, stacked on PR 1, WIP

The gatekeeper's GO and its conditions 1 to 8 are in the Comments of issues E8-11 and E8-12. "Links built in steps" (session_01G7qCukPrsSUyDMm7FiuCUK) changes none of these files and adds no row; its case, the steps `<link>@<year>`, is built and tested.

E8-12, built: `energization.schedule_rows` (one row per hour, link plus steps <= E), chained in `build_lp_chain`; by hand in `island_study` and `_verify_feasible`; the contingency dispatch's own import variable; the carbon-free hint; the row's shadow price goes to `links_t.mu_upper`, before the objective rescale. PR 1's `sizes` argument is removed.
Tests: `test_energization_extendable.py` and `test_energization.py`, 37 passed; 14 of the new ones fail on the old engine. **Not run since the change: every other test file**, the sizing loop's included.

E8-12, left:
- Condition 1: `apply_energization` is undone after the solve, so readers of the saved network never saw the schedule in `p_max_pu`; most use `capped_mw`. Read in the code, not tested: finance_case 1586, flow_service `_import_limits` (entered `p_nom`, no schedule), mc.py 312 and 381, rbd.py 547, eh_setup.py 96, plausibility.py 354, profile_gen/apply.py 1093, pcs_statcom.py 152. The reliability import test (30 MW schedule, larger solved size) is not written.
- Condition 4: a guard or list of the solve calls. `island_survival` fixes every size first, so it stays on the `p_max_pu` path; it needs its own test. `operational.py`, `operational_gap.py` and `process_uc.py` 505 were not checked.
- A firm agreement with a connection fee, the loop before the freeze with the reduced year off, and SCLOPF have no test yet. `test_a_rolling_run_...` uses a fixed link.
- The rolling and myopic paths rebuild `mu_upper` per window: only the full solve's dual is tested.

E8-11: not started. The lever is `levers.py` `apply_lever_scenario("import_cap")`; `rated` in `compare_lever_scenarios` reads the entered `p_nom`.
Then: release note, mutants, mp-code-review, prepush, PR after PR 1 is on master.

## PR 3

LOOP-SIZE-DOWN-1, plan in the Comments of issue E8-05.
