<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-05 · A · The operating-cost sensitivity does nothing for a generator with a fuel curve

Status: needs-triage

**Wrong.** The "Opex ±15 %" step multiplies `marginal_cost` on a copy of the solved project (`services/ic_sensitivity.py` `opex_step`, 118-160) and then solves it. The solve rebuilds `marginal_cost = slope × fuel_price` and `stand_by_cost` from the fuel curve (`services/fuel_curve.py` `apply`), so the step is undone. The record still lists the generator as changed. `fuel_price`, `om_cost_per_run_hour` and `stand_by_cost` are never touched.

One 6 MW genset with a curve, one day standing for a year (`e5-scripts/curve.py`):

| Step | `marginal_cost` after the step | At the solve | Solver's cost, EUR/yr | Right, EUR/yr |
|---|---|---|---|---|
| base | - | 192.00 | 4 768 360 | 4 768 360 |
| +15 % | 220.80 | **192.00** | **4 768 360** | 5 472 664 |
| -15 % | 163.20 | **192.00** | **4 768 360** | 4 064 056 |

**Routes.** Right figures by hand (fuel, no-load fuel and run-hour cost × the factor, start costs unchanged) and by solving with `fuel_price` and `om_cost_per_run_hour` × the factor: the same to the euro.

**Who sees it.** The sensitivity chart: the opex bar is missing this generator's whole running cost, so opex looks harmless where fuel is the largest cost. The three shipped templates checked so far have no fuel curve; it takes one typed by the user.

**Fix, for the builder.** Scale the curve's own inputs (`fuel_price`, `om_cost_per_run_hour`) when a curve or a run-hour cost is set. Test: the table above.

**Shipped templates (checked on all nine, `e5-scripts/affected.py`).** No figure changes. None has a fuel curve.
