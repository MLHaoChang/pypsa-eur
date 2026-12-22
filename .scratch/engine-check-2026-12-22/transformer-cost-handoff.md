<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: the sizing loop's transformer cost (E8-01 to E8-04)

Issue files: branch `claude/engine-check-e8-loops`, `.scratch/engine-check-2026-12-22/issues/e8-0*.md`.
Copy the conditions below into their Comments. The engine fix is written; what is left is listed below.

## GK A2 (5): GO on the plan, with conditions

Answers: (a) keep a built transformer, do not resize it; (b) limit the energization change to the loop;
(c) `import_cap` in `levers.py` is a separate issue. A second separate issue: ordinary projects with an extendable,
scheduled link, where the loop's rounds before the freeze ignore the schedule too.

- **C1** Built link: p_nom, limits and extendable stay as entered in every round. Check the need against its own
  rating before the library. The result says it is existing, was not resized, and the typed sizes were not used.
- **C2** A check or cut on an assumed rating says "(assumed rating)". Test: tag missing, rating typed, rating saved.
- **C3** Choose only sizes up to the link's p_nom_max. None covers the need: fail with an import cut at the largest
  allowed. None allowed at all: refuse by name before the first solve. `p_nom_set` counts as a size the user fixed.
- **C4** With a capex budget and `reduce` off, never "converged" on the unrounded size; one closing solve at the
  rounded size. Without a budget the warning is enough. Test: a budget 103 MVA meets and 125 MVA does not.
- **C5** "A cut was lost" compares two rounds only when their frozen sizes are the same. A test keeps the warning
  for a cut that really was lost.
- **C6** PR body: every reader of the link's p_nom in the loop's solve chain and on the solved copy (forward checks,
  `firm_power`, BESS table, `sheet_from_solved`, chain feedback) and what each reads now.
- **C7** An old pick reads out of date only where the new rule can give another figure (the link has a capital cost,
  was fixed, or has a p_nom_max below the picked size), with its own reason: the compared costs left out the
  transformer, run the comparison again. Any other old pick stays as it is. Test both sides with a file master wrote.
- **C8** Chain feedback's RAM check gets the transformer through `capacities()`: name each changed expectation, give
  one before/after.
- **C9** `test_the_project_capex_budget_binds_inside_the_loop` takes its budget from a row without the transformer:
  correct it and say so in the PR body.

Reviews: GK A2, second pass (ask the coordinator), UX for the texts of C1, C2, C7. Security only if a route's input
changes or a project file is newly read (C7 may need that, see below).

## Built (this commit)

- `sizing_loop.py`: `unfrozen` read from the last row's `frozen` (E8-03); `closing_solve`, one solve at the library
  sizes with basis `library_sizes`, only without `final_solve` (C4); "a cut was lost" only between rounds with equal
  frozen sizes (C5).
- `sizing_loop_runner.py`: `_freeze` holds by equal bounds, p_nom as entered, module size dropped (E8-01, E8-02);
  `_allowed_sizes` / `_size_limits` and the refusal in `_check_inputs`, so the route answers 422 too (C3);
  `_built_rating` for a link not extendable or with `p_nom_set` (C1), result key `existing_transformer_mva` and one
  warning; `rating_assumed` on `SizingInputs`, refused in a request by `project_inputs` (C2); `_has_capex_budget` (C4).
- `energization.apply_energization(n, sizes)`: only the loop passes `sizes`.
- `routers/compare.py`: sets `inputs["rating_assumed"]` from `sources["pq"]["s_n_mva"]`, after `project_inputs`.
- `intent_table.py`: `build_row(..., link)`; new row keys `cost_rule` (marks a row made since the fix) and
  `loop_warnings` (the loop's part of `warnings`).
- C7: `chosen_sheet.cost_left_out` decides, `campus_electrical_service._saved_link` reads the link's columns from
  `network.nc` (non-blocking lock, only when the file's sha256 is the one the comparison ran on), `_sheet_state` gives
  the state and the new `stale_reason` (`inputs` | `transformer_cost`). `FORMAT` is unchanged. An old pick whose link
  cannot be read, or whose network changed since, reads `unknown` instead of `fresh`: name this in the PR body, it goes
  a little beyond C7. Limit: an old pick that converged in the freeze round with `reduce` off holds the unrounded size,
  so a library size above p_nom_max is not seen when the link has no cost.
- UI: `ControlSettingsSheet.tsx` shows the second reason; `IntentComparisonSection.tsx` shows the loop's notes as
  sentences. Before, any loop warning showed only as "Grid-code warning". UX has not been told or asked yet.

## Numbers (24 h campus, 100,000 EUR/MVA a year)

68,090,177 shown, 80,590,177 right at 125 MVA; unrounded 78,572,083 at 103.36 MVA. GK A2's prototype: 77,265,252 then
80,590,177; with p_nom = 40 it is 76,590,177.

## State of the tests

Written: C1 to C5, C7, C8 (`test_the_frozen_transformer_is_one_of_the_planned_capacities`), the C2 route test, two
frontend tests. The C7 fixture `tests/fixtures/chosen_sheet_before_e8_01` was written by master's own code at
05ac647b, from the 24 h campus; it holds the wrong 68,090,177.
Existing tests changed, to name in the PR body: three spies take the new optional argument (`energize`,
`blocking_prepare`, `boom`); `_result()` files its library size under `poc` and the row test passes that link; the row key
lists of `test_intent_comparison_endpoint.py`, `test_bess_requirement_pr2.py` and the no-pick listing got the new keys.
Last run: test_sizing_loop_{commercial,uc,firm_power_ram,seed,runner}, sizing_poc_xr, intent_table,
intent_comparison_endpoint, chain_feedback_template and _wiring, bess_requirement_pr2, bess_floor_cut and
homer_fuel_curve: one failure, the `boom` spy's old signature, corrected after it and re-run alone. In the run before
that: test_sizing_loop, chosen_sheet, campus_control_settings_sheet and intent_comparison_dc_template without a
failure. Frontend: the two changed test files and `tsc` pass. Not run: the full backend suite, random order, prepush.
tsam also needs scikit-learn (`pip install scikit-learn`): without it the reduced rounds silently solve the full year
and four tests in `test_sizing_loop_runner.py` / `_commercial.py` fail, on master too. In the last run it was installed.

## Left for this PR

1. C9: `test_the_project_capex_budget_binds_inside_the_loop` is unchanged and its comment still tells the old story.
   Take the budget from a row that holds the transformer, and say so in the PR body.
2. `ruff check` on the changed files: 8 errors reported, not looked at (some may be older than this branch).
3. C6 table for the PR body. Read so far: once frozen the link takes the same extendable paths as in round 1, so no
   wrap can newly refuse it. `island_study` applies the schedule outside the loop. `firm_power` rates generators and
   storage units, not links, so the dropped module size does not reach it. `contingency_dispatch` reads limits only for
   links that are not imports. Not checked: `_apply_modelling_assumptions`, `operating_reserve`, `lp_bindings`.
4. The four feedback test files on the fix, and #3059's test (see People).
5. mutants.py on the changed modules, mp-code-review, release note (name the wrong figure: the comparison's cost left
   out the transformer, 68,090,177 shown for 80,590,177), prepush.sh, issue files e8-01 to e8-04 with C1-C9, the PR.
6. Texts to UX before the PR: the existing-transformer warning, "(assumed rating)", the sheet's second reason, the
   refusal when no size fits the link's limits.

## Two issues to file, not reproduced yet

- `levers.py` `apply_lever_scenario("import_cap")`: for a cap > 0 it sets p_nom and p_nom_max to the cap and
  p_nom_extendable to False. By reading, an extendable link's capital cost then leaves the objective while the
  options are compared on cost; no numbers yet. Tell the coordinator the result.
- `energization.apply_energization` skips a link whose static p_nom is not above 0, and otherwise divides by it, so an
  extendable link's schedule does not limit its solved size. The docstring says "not yet supported, see slice P5c".
  No numbers yet.

## Second PR: LOOP-SIZE-DOWN-1 (E8-05, owner's choice, 22 December)

Also try the library size below and keep the cheaper one that passes every check; one or two more solves are accepted.
Compare full costs with the transformer in both. The size below goes through every check from scratch, with its own
cuts. If it fails, is infeasible or runs out of rounds, the larger stays and the result says so. The result names both
sizes and both costs. A stop during the extra solve keeps the larger size. Test: the four-size brute force at 100,000
and at 10,000 EUR/MVA a year.

## People

- #3059's builder, session_01G7qCumLuZ17r3wJXkyysNH: this fix merges before #3059; message it when the fix is on
  master. It edits none of this fix's files. In `routers/compare.py` it moves a block into `project_sizing_inputs`:
  keep the signatures of `project_inputs` and `_check_inputs(network, SizingInputs(**inputs))` and what
  `project_inputs` returns; C2's flag is set in that same block, so expect a merge there. Also run
  test_chain_feedback_template, _template_wiring, _run and _bound_inputs on the fix. Run its test once on the fix (do not merge its
  branch): `claude/dc32-feedback-frozen-cost-test` at c1f5bd970135301e02d78a15ab8b0e15349aba63,
  `tests/test_chain_feedback_template.py -k test_a_larger_frozen`. It suggests p_nom = 0; keep p_nom as entered
  instead, so built capacity is not charged again.
- Loop checker, session_01G7qCun9cReBDbkyQmPUEMW: send it the head for the e8 cases, and run them yourself first.
- e8-10 (time limit read as finished): the sizing loop is not affected, by reading `sizing_loop._solved`.
