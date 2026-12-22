<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: study cost and cost per MWh, PR #3060 (2026-12-22, fourth session)

Branch `claude/study-cost-lcoe-1222`. All three reviewers answered on 9c24f14c with NOT OK (read their PR comments). No OK yet. `definition.md` holds the definition and the owner's decisions.

## Done on this branch since 9c24f14c

- **Second pass (session_01G7qCun7XQgjHit5wYjwtUv), asks 1 to 4 and the first "smaller" one:** switched-off Loads left out of demand and products (their shed still counts); an old report's `tea` section and completeness corrected with the block; tests for the snapshot column of each term and for the ENS the sweep gives the knee. Not changed: `study_cost` with no shed record at all returns the full objective (as on master; no screen reaches it).
- **UX (59, session_01G7qCunjy9oL7wbeRWj5SV8), asks 1 to 7**, with new shots. The 3-* shots use mocked answers, the 4-* shots a real study. `shots-harness/run.sh` retakes them.
- A bug of my own, found in the shots and fixed: code comments showed as text in Guided's cost tile.
- `test_study_cost_templates`, `test_energy_hub_report_p5` and `test_energy_hub_lcoa` passed on ebf07a2e, before the UX changes. After them, `test_study_cost_basis`, `test_adequacy_frontier`, `test_eh_study_cost_not_established`, `tsc` and the vitest files of the changed panels passed. `prepush.sh` has not run.

## Left

### 1. GK A (69, session_01G7qCumcsyvQK4kVA28TtBb): four asks, none built

1. **Old cost per MWh in both stored copies.** `_map_eh_study_mirror` corrects `eh_study_record["report"]` only; `/results/eh_reference_design` serves `eh_reference_design_report`. Test by save, reopen and read the route.
2. **Other old stored figures withheld too.** Test one old and one new record per kind. The plan I had, not built:
   - Every reader of `results_state.pkl` goes through `routers/projects.py::_unwrap_results_state` (load, background context, results bundle, `compare._saved_results_state`). Correct there, once. The save (about line 3507) adds a marker such as `"cost_basis": 1` to the envelope; an envelope without it is old. Don't raise `__schema__`: other builds would drop the results. Move `withhold_old_cost_per_mwh` into a new module with the rest.
   - A new reason code in `solve_basis.REASON_TEXT` and in the `CostNotEstablishedReason` literal (`models/adequacy.py`), with the words "run the study again".
   - Staged = `period_basis == "npv_multi_period"` of the report or of `adequacy_report.cost`. The redundancy, lever and DtC tables and `eh_front` do not carry a period basis, so take it from those siblings.
   - The old error also came from product shed (h2 09), and `achieved_ens_*` counts electricity only. For the report read `multi_energy.payload.ens_by_carrier_mwh` too; for `adequacy_report` read `last_lost_load["lost_load_cost_eur"]`. The option rows do not show product shed, so withhold them on every staged product site.
   - Report: headline, `cost` section and completeness, `tea`, frontier points and knee, the `levers` (also `base_cost_eur`), `redundancy` and `dtc` payloads (`planning` nested under "stress+planning"). Then the same tables under their own keys, and `eh_front` (capex, opex, total, CO₂ price) on staged plans.
   - Product and heat sites: a `multi_energy` section that is present and not `skipped` means the site has non-electrical Loads. If it is `skipped`, the old single-period figure was right, even with an idle electrolyser.
   - The PR body's "Not in this PR" line about stored staged reports then goes.
3. **CO₂ price with multi-investment off:** `front._period_shadow_factor` returns 1 when `assumptions.solve_multi_investment(n) is False`. Test: the hand case in `test_adequacy_front` (about line 972), 80 EUR/t. `apply_co2_cap` makes the cap 10 times too loose there: older, file it as `issues/02-…` or fix it.
4. **Two buses short of the same product:** put the bus in the finding's id (`eh_review.py`, from `solve_basis.unmet_products`) and name the place in the title when a product appears more than once. `ResultsCard.productShortLines` needs the same place: it uses its text as React key.
5. GK A also wants the second pass's hand figure of 49.12 EUR/MWh (switched-off 3 MW Load, two periods) pinned. My test pins the served energy of another hand case.

### 2. Mutants (L8)

By hand, all killed: GK A's three (discount dropped from the shed only, years dropped from the energy only, years instead of F), the three column swaps, the knee's ENS, three on switched-off Loads, the old section.

`mutants.py`, each module against one test file:

| Module | Test | Killed | Survived | State |
| --- | --- | --- | --- | --- |
| solve_basis | test_study_cost_basis | 35 | 5 | stopped at 40 of 168, on ebf07a2e |
| front | test_study_cost_basis | 13 | 3 | done, on 9c24f14c |
| eh_review | test_study_cost_basis | 30 | 0 | stopped at 30 of 37, on 9c24f14c |
| levers | test_study_cost_basis | | | not run |
| evidence | test_report_evidence | 6 | 15 | done; run it against test_study_cost_basis, which tests those lines |
| eh_study | test_eh_study_cost_not_established | 6 | 15 | done; that test covers the no-cost path only, so run the survivors against test_study_cost_templates |
| assumptions | test_te2e18_objective_basis | 0 | 1 | stopped at 1 of 3 |

Survivors to argue or test:

- `front.py:456`, two on `years > 0`: equivalent, years are never negative. `front.py:589` `total is None and rep` → `total is None`: not judged.
- `solve_basis.py` (lines of ebf07a2e): 124 finite objective, 126 `captured or {}`, 152 and 237 early return without products, 190 no Loads. 152 and 237 look like shortcuts only; 124 and 190 need a test or an argument.
- `assumptions.py:140` `meta or {}`: not judged.

### 3. Then

Remaining reviewer-free checks: `prepush.sh`; mutants section, "Not in this PR" and the shots' mocked data in the PR body; the release note still fits. Push once, ask GK A (69), the second pass and UX (59) for that head, CI green, `premerge.sh 3060`, `premerge ok <sha>` to the merge lead session_01G7qCuixbp3yC9TzrepRJZs. Remove this note before the merge.

## Known limits

- `issues/01-weights-read-after-the-solve.md`: `energy_cost_rows` and `objective_decomposition`.
- Compare runs the hour figures together (older; UX: file it). The 610 to 1,105 h/yr range is #3056's.
- React warns of two children with one key when the front panel renders the `degenerateRecord` fixture. Not looked into.

BC-LCOE-1 (GK B) is a separate session.
