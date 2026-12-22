<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: study cost and cost per MWh, PR 1 (2026-12-22, second session)

Branch `claude/study-cost-lcoe-1222`, no PR open. Read `definition.md` first: the definition, the owner's answers, the figures, and GK A's GO with L1–L8.

## Built

- STUDY-LCOE-2: `solve_basis.PRODUCT`. A site with a non-electrical Load that asks for something has no cost per MWh. `TeaBlock` has `lcoe_status` (`skipped` = left out) and `lcoe_note`. The study's `tea` section is "ok" where a cost per kg or tonne exists, "skipped" on the concentrator. The report keeps the `tea` block in every case, so readers can say why.
- The reason shows in the Expert panel, the report's headline, techno-economic, frontier, levers, redundancy and planning tables, and the review (one finding, not three).
- "undiscounted" in the buy-in and shortfall rows, in `reports/evidence.py` and `notCounted.ts`; the parity fixture is regenerated.
- Unmet product finding: high from 1 % of demand, medium from 0.1 %, low below. The unedited staged concentrator reads low (1,830 t).
- The Expert tile says "Cost per MWh served (study)" instead of "LCOE".
- Release note with the table: `doc/release-notes.d/claude-study-cost-lcoe-1222.md`.
- The previous session pushed its own version of STUDY-LCOE-2 (d030ef8d) while this one ran. It is merged; the code is this session's, which covers it.

## Measured

`template_figures.py`, all nine templates and both cut hubs, on this branch and on master: the study cost is the same on all nine; the figures are those in `test_study_cost_templates.py`. Staged hub, electrolyser cut: 56,560,369.94 EUR, against −3,725,652,222.60 on master.

CO2 price (L6), one solve per template with a cap at 80 % of its own emissions, old and new factor on the same solve (`co2_prices.py`), EUR/t:

| Template | Before | After |
| --- | --- | --- |
| eh_h2_hub_staged | 2.24 | 3.24 |
| eh_site | 326.45 | 500.00 |
| eh_microgrid_staged | 3,461.95 | 3,461.95 (the dearest period is 2027, factor 1) |
| eh_ammonia_staged | 9.93 | 17.06 (re-run with the study's own pack: the same) |
| eh_concentrator_staged | 3,453.40 | 3,453.40 (the dearest period is 2027, factor 1) |
| eh_datacenter_staged | none | none: no plan at 1.773 times its average emissions, and at 1.781 times the cap does not bind |

The yearly cost divides by 12.90 years, not 18.

## Tests

Passed after the change: test_study_cost_basis, test_results_read_study_solve, test_study_solve_fallback, test_energy_hub_lcoa, `test_adequacy_front -k "discount or hand_point"`, `tsc`, and vitest on FrontierPanel, SummaryTab, EhReferenceDesignPanel, SizedDesignTable and CostReasons.

**Written, never run:** `test_study_cost_templates.py` (its literals come from the runs above; the cut-hub test too), and the edited assertions in test_adequacy_coupling_endpoint, test_adequacy_margin_loop and test_adequacy_frontier. test_sized_design_parity was edited and its fixture rebuilt, but the backend test was not run.

`test_results_workbook_views._network` now carries the "no discount" stamp, and one expectation in test_results_read_study_solve changed: the shed comes off at the weight the LP charged (1), not the 10 years.

## Left for PR 1

1. `scripts/coord/affected-tests.py` (full set), all of vitest. Neither was run.
2. Loop panels: no test that LoopPanel and MarginLoopPanel show the reason (`CostReasons` itself is tested).
3. L6: the two missing CO2 rows and the ammonia one. L8: `mutants.py` on solve_basis, eh_report, eh_study, eh_review, front, frontier, report, reports/evidence; GK A's three named mutants (discount dropped from the shed only, years dropped from the energy only, years instead of F).
4. L1, the grep for the PR body. Readers of `investment_period_weightings["objective"]` outside the helper: the solver and `commercial/lp_bindings` LP terms, `connection`, `process_uc`, `reserve_products`, `renewable_fraction`, `solver/diagnostics` (build the LP or log inside the run); `objective_decomposition` (reads the same stamp). `plausibility._lost_load` takes its weights as an argument and no caller passes them. **One real leftover:** `lp_bindings.energy_cost_rows` reads the restored weights after the solve (commercial cost rows, not the study cost). Not checked further; tell GK A and the coordinator.
5. `mp-code-review`, `scripts/coord/prepush.sh`, the PR. `ruff check` reports six findings in touched files (UP037, UP035, D301, two F401, D403); not checked whether master has them.
6. Tell GK A: STUDY-LCOE-2 replaces L5's 26.7, 25.7 and 514.8 and L4's figure for `eh_h2_hub`. Ask GK A to confirm that a heat load counts as a product, and the three severities.
7. `models/adequacy.TradeoffPoint` lacks `ens_on_cost_basis_mwh`; check whether anything validates against it.
8. Reviews: GK A session_01G7qCunN5merhGZEy8dEEHK, UX (58) session_01G7qCujtoP1sHnn5eb9oF8h; `review <pr>: second pass` to the coordinator. `premerge ok <sha>` to the merge lead, session_01G7qCumuWMef6M2NmvCC2mN.

PR 2 (BC-LCOE-1, GK B area) is a later session: its plan states the threshold for "almost none". Reproduced: 74.08 on master, and the investment adds about 0 MWh.
