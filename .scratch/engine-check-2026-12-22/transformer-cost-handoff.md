<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: the sizing loop's transformer cost (E8-01 to E8-04)

Issue files: branch `claude/engine-check-e8-loops`, `.scratch/engine-check-2026-12-22/issues/e8-0*.md`.
Copy the conditions below into their Comments. Only tests are written; no engine code has changed.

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

## Design worked out, not built

- `_freeze`: stay extendable, p_nom_min = p_nom_max = size, p_nom as entered, p_nom_mod = 0, resize the two pq tags.
- Allowed sizes: library values from max(p_nom, p_nom_min) up to p_nom_max, plus p_nom itself when it is > 0.
- Built link (not extendable, or p_nom_set given): rating = its `pq_s_n_mva` tag. Return no `library` key, so the
  controller freezes nothing, and give the comparison column the rating separately, or it reads empty.
- `apply_energization(n, sizes=None)`: the loop passes the pinned size; it divides by static p_nom today, often 0.
- `sizing_loop`: decide `unfrozen` from the last row's `frozen`; a closing solve is needed only then. The tail's texts
  say "full-year solve" and "reduced-year rounds passed", which would be false for it. `_who` and `_label_uc` read
  the row's `basis` ("full_year").
- `_transformer`: once frozen, `library` is the frozen size.
- `intent_table.build_row`: take the link name; `compare_intents` has it on the inputs.
- C2: `sources["pq"]["s_n_mva"]` in `routers/compare.py` is "project", "request" or an "assumed: ..." note. The form
  sends only typed pq values, so this tells the three cases apart. The server must set the flag, never the request.
- C7: keep `chosen_sheet.FORMAT` byte for byte, since `read_chosen` compares it and would refuse old picks. The pick
  does not store the link's name; it is the key in `row.assets` that is neither a store, charger, s_x nor p_sm/e_sm/q_*.
  The capital cost and limits are only in the saved network, which `control_settings_sheet` does not read today.
- Reserve margin: refuses an extendable `grid_import`, so a built (fixed) link must never be made extendable.

## Numbers (24 h campus, 100,000 EUR/MVA a year)

68,090,177 shown, 80,590,177 right at 125 MVA; unrounded 78,572,083 at 103.36 MVA. GK A2's prototype: 77,265,252 then
80,590,177; with p_nom = 40 it is 76,590,177.

## State of the tests

In `test_sizing_loop_runner.py` and `test_intent_table.py`. Failing on master by design: final cost (two cases),
ranking, budget, freeze-round warning, frozen size label, column for another link name. Passing on master and meant to
stay so: module size, connection schedule. Not written: C1, C2, C3, C4, C5, C7, C8, C9.
The container had no tsam or pytest-xdist; `pip install --no-deps tsam==2.3.9 pytest-xdist execnet` was enough.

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
