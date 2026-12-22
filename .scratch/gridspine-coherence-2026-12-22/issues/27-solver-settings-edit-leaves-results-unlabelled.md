<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 27 A solver-settings edit leaves the results without an out-of-date label

Status: needs-triage
Size: M
Review: GK B + UX
Source: found while building 09 and 16, 2026-12-22, master 7f170830
Evidence: CONFIRMED for `/results/scuc` by `tests/test_out_of_date_readers.py::test_a_solver_settings_edit_labels_the_loss_of_a_unit_record`; READ-ONLY for the other readers
Related: 16

## What

After an edit of the solver settings alone, the project flow says the optimisation is out of date. `results._results_run()` still picks the live run, because only a network edit sets the "kept run" marker (`dispatch_status.note_edit_kept`). So the results readers answer 200 with the last run's figures and no `X-Results-State`.

`/results/scuc` uses the flow's verdict and says `out_of_date: true` in its body, so its card is right. It sends no header, because one labelled 200 makes the Results band appear for the whole project, and the band must not depend on a "Cover the loss of a unit" record (UX and gatekeeper, 2026-12-22). So after such an edit nothing else on the results pages says that the run is out of date.

## Fix and acceptance

Label every reader that serves the live run by the flow's verdict, in one place (`services/results_source_middleware.py` or `_results_run`), instead of one reader at a time.

- [ ] After a solver-settings edit every reader below sends `X-Results-State: out_of_date` with its figures, `/results/scuc` included, and the band appears on any project
- [ ] Putting the setting back removes the label
- [ ] An edit the dispatch does not depend on (a commercial term) adds no label

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

The readers, all under `/api/results`: asset_economics, billing, carrier_kpis, cfe_score, cost_breakdown, curtailment (and by_cause), economics_by_carrier, emissions, energy_flows.csv, front/apply, headline_kpis, lcoh, line_duals, loads, losses, lost_load, objective_decomposition, operating_reserve, plausibility, price_drivers, prices, process_view, renewable_fraction, statistics, unit_commitment and value_flows, with the component dispatch tables (`routers/results.py`); the displayed results (`routers/results_displayed.py`); firm_power, contingency_dispatch and lcoa (`routers/firm_power.py`, `contingency_dispatch.py`, `product_cost.py`). `services/campus_electrical_service.py:1018` reads the same run. The label belongs in `services/results_source_middleware.py`; the marker is in `services/dispatch_status.py`.
