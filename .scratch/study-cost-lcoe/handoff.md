<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: study cost and cost per MWh, PR 1 (2026-12-22)

Branch `claude/study-cost-lcoe-1222`, no PR open. Read `definition.md` first: the definition, the figures, and GK A's GO with L1–L8.

## State

The backend and panels are built. `services/adequacy/solve_basis.py` is the one helper: the weights, study cost, served and shed electricity, objective years, unmet products and the reason texts. The no-discount exception is read from the stamp `n.meta["pypsa_gui_solve_discount"] = None` through `assumptions.solve_discount`; no stamp at all is "unknown".

Measured on this branch with `template_figures.py`: all nine templates that run the study give the proposed figures, the three single-period ones the same as master. `eh_h2_hub_staged` with the electrolyser cut gives 56,560,369.94 EUR (h2 09). Ammonia buy-in reads 580,667 MWh (h2 11). The unmet-hydrogen finding shows on both cut hubs (h2 10). It also shows on the **unedited** staged concentrator: 1,830 t short, under 0.1 % of demand. Ask GK A whether that should be a finding.

Passed: test_study_cost_basis, test_energy_hub_report_p5, test_eh_study_cost_not_established, test_adequacy_coupling, test_figure_words, test_energy_hub_review, test_results_source_middleware, test_adequacy_report, `test_adequacy_front -k shadow`, `tsc`. **Not run since the change:** the full affected set, all of vitest, the rest of test_adequacy_front.

## Waiting on

Owner answers, through the coordinator:

1. Discount the energy as the cost (built that way).
2. What product hubs show. Built as electricity only, with no note. If the answer is "leave it out", return a named reason from `served_electricity_mwh` when a non-electrical Load exists; that changes L5's 26.7, 25.7 and 514.8, and the single hydrogen hub in L4.
3. The finance LCOE (dc-expert 26): PR 2, GK B. Reproduced: 74.08 against 1,618.

## Left for PR 1

- L1: the grep list for the PR body. Readers left outside: the solver and commercial code (they run inside or build the LP), `objective_decomposition` (reads the same stamp), readers of `years` only, and the edit and hash code. Check `plausibility._lost_load`'s callers.
- L2: one test per consumer. The report chapter (`reports/evidence.py`) does not show the reason yet: the headline cost, cost per MWh, frontier, levers and redundancy tables. Check `reports/figures.py` too.
- L3: add "undiscounted" to the buy-in and shortfall words in both `reports/evidence.py` `_slack_rows` and `results/notCounted.ts`, which must match; pin both words.
- L4, L5, L7: template literals as tests (the staged ones take 15 to 60 s each), the two-period PV ÷ PV hand case with fixed, series and hydrogen loads, and the finding present and absent.
- L6: the CO2 price before and after per template, and a literal test on discounted weights.
- L8: mutants, release note with the table, `scripts/coord/prepush.sh`, `mp-code-review`.
- UX: panels and labels change, so the PR needs the UX reviewer and `review <pr>: second pass, UX` to the coordinator. `premerge ok <sha>` goes to the merge lead, session_01G7qCumuWMef6M2NmvCC2mN.
- `models/adequacy.TradeoffPoint` lacks the new `ens_on_cost_basis_mwh` field; check whether anything validates against it.
