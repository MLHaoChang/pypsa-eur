<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Two readers still take the restored period weights after the solve

Status: needs-triage

Neither feeds the study cost or the cost per MWh served. GK A's L1 asked for the list. `services/adequacy/solve_basis.period_weights` is the reader to reuse.

## 1. `commercial/lp_bindings.energy_cost_rows` (low)

It weights the energy import and export cost by `investment_period_weightings["objective"]`, which the solve has restored by then.

Repro on a two-period network (years 3 and 5, stamped LP weights 3 and 4), a 10 MW import Link at 50 EUR/MWh all year: the row reads 35,040,000 EUR, the LP charged 30,660,000 EUR.

Limited reach, read from the code: `commercial/cost_rows` replaces this total with its own, weighted by years, as every other row of `cost_breakdown` is (undiscounted money). So the breakdown looks right, and the wrong total is the one `energy_cost_rows` returns by itself. To check: who else reads it, and a network whose `objective` weights differ from its `years`.

## 2. `results/objective_decomposition` (low)

On a staged network solved with multi-investment off, PyPSA counts each period once, but this reader prices the LP side with the network's weights. `solve_basis` handles that case since this PR, from the stamp `pypsa_gui_solve_multi_investment`. Seen in the code, not tested.
