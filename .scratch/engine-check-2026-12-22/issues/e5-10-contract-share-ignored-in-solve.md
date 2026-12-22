<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-10 · A · A contract for part of a plant's output is charged in full in the solve

Status: needs-triage

**Wrong.** A contract that changes the dispatch, with the site as buyer, adds its price to every MWh the plant makes. The covered share is ignored (`services/commercial/lp_bindings.py:2094-2150`, `_ppa_dispatch_spec`: `out[a] = price`). The bill, and so the investment case, does apply the share (`contracts.py`, `mw * share`).

One site: 1 MW load, 1 MW on-site plant, grid power at 60 EUR/MWh, a year of hours, contract for half the output (`e5-scripts/share.py`):

| Contract price | What the solve does | Solver's contract cost, EUR/yr | Settled by the bill, EUR/yr |
|---|---|---|---|
| 80 EUR/MWh | plant off, buys 8 760 MWh from the grid for 525 600 EUR; running the plant would cost 350 400 | 0 | 0 |
| 50 EUR/MWh | plant runs | **438 000** | 219 000 |

**Routes.** By hand (8 760 × 0.5 × price), and by the contract engine on the same dispatch. The cost breakdown reads the solver's figure (`cost_rows.py:248`), so cost breakdown and bill differ by a factor of two.

**Who sees it.** Any buyer with a share below 100 % and "changes dispatch" on: wrong operation, wrong sizes, wrong cost breakdown. No shipped template does this.

**Fix, for the builder.** Multiply the price by the share in `_ppa_dispatch_spec`, and count the lower cost in the solve's record. Test: the table above.
