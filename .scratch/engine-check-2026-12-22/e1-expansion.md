<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1: sizing solve (capacity expansion and dispatch)

Checked at `5e64adbec8`. Each figure below was recomputed without the engine: by a plain LP written from the typed inputs
(`harness/e1_independent_lp.py`, `tests/test_engine_check_e1_reference.py`), by hand, or by enumeration.
Hand cases for the faults: `harness/e1_findings.py`. Code paths are under `pypsa-gui/backend/`.

## Shipped templates rebuilt

| Template | Optimised cost, EUR | Rebuild | Capacities |
|---|---|---|---|
| `eh_h2_hub` (one period) | 9 022 030.05 | equal | equal: wind 28.261, solar 55.934, fuel cell 10 MW |
| `eh_h2_hub_staged` (staged) | 120 293 441.60 | equal | all equal |
| `eh_microgrid` | 3 473 806.33 | equal | equal: battery 7.519 MW |
| `eh_ipp_hybrid` | -4 554 712.68 | equal | equal: battery 32.24 MW |
| `eh_microgrid_staged`, frequency rows off | 34 986 378.66 | equal | equal |
| `eh_datacenter`, frequency rows off | 47 174 332.18 | equal | equal |
| `eh_datacenter_staged`, frequency rows off | 411 393 728.87 | equal | equal |

Dispatch totals agree; where wind and solar cost the same their split differs and their sum does not.
The last three ship with frequency rows on; those rows were not rebuilt.

## Figures

| Figure | Unit | How it was checked | Where | Result |
|---|---|---|---|---|
| Capacities bought | MW, MWh | plain LP, seven templates | `services/solver_service.py` | equal |
| Capital cost per year | EUR | annuity plus fixed cost, by hand | `services/solver/assumptions.py` | equal |
| Period weights, retirement, replacement | EUR | hand: 5 and 10 years at 7 % | `services/solver/assumptions.py` | equal |
| Total system cost | EUR | objective and cost lines | `services/cost_totals.py` | E1-05 |
| Energy balance with typed build years | MWh | hand | `services/solver/assumptions.py:1400` | E1-01 |
| Storage balance, one period | MWh | plain LP | PyPSA | equal |
| Storage balance, staged | MWh | hand | `services/asset_schema/not_offered.py` | E1-02 |
| Curtailment | MWh, % | hand and period split | `services/results/curtailment.py` | E1-03, E1-04 |
| Bus prices | EUR/MWh | dual over weight, three templates | results routes | equal where the price is unique |
| Emissions | t | output / efficiency x factor | results routes | equal: 5 871.81, 462 041.05, 2 855.08 |
| CO2 price | EUR | hand | `services/solver/assumptions.py:794-872` | equal with one efficiency value; E1-06, E1-13 |
| CO2 limit and its price | t, EUR/t | hand: 250 EUR/t | results state | equal |
| Energy tariff, import and export price | EUR | plain LP | `services/commercial/lp_bindings.py` | equal |
| Demand charge, rising tiers, yearly peak charge | EUR | plain LP, 12 months of one day | `services/commercial/lp_bindings.py` | equal to 1e-15 |
| Demand charge on a week | EUR | plain LP | same | E1-07 |
| Reserve margin, operating reserve | MW | hand: 11.5 and 7.25 MW | `services/solver/` | equal |
| Least renewable share | % | hand: 80 % | `services/solver/` | equal |
| Investment budget | EUR | hand | `services/solver/objective.py` | equal staged; E1-10 |
| Unit commitment | EUR | all 256 patterns of 8 hours | PyPSA | equal |
| Ramp limits, staged | EUR | each period alone | PyPSA | E1-09 |
| Step-by-step (myopic) and rolling runs | EUR | hand | `services/solver_service.py` | equal |
| Line losses | MW | r x f^2 / V^2 | PyPSA | 6 to 8 % above, from the straight-line approximation |
| Load scaling | MW | hand | `services/adequacy/demand.py` | equal for profiles; E1-08 |
| Unserved energy, demand response | MWh, EUR | hand | results routes | equal |
| Market value, capacity factor | EUR/MWh, % | row's own sums | `services/results/carrier_kpis.py` | E1-11 |
| Frequency-cut estimate | EUR/yr | hand | `services/solver/island.py:1117` | E1-12 |

The ratchet case ran and matched, but the ratchet did not bind, so it proves little.

## Where inputs come from (only those met in the checks)

| Input | Source | Shown | Changeable |
|---|---|---|---|
| Build year | typed, or 0 | yes | yes, but overridden at solve time: E1-01 |
| Per-period storage cycle | PyPSA default "no"; templates set "yes" | no | no: E1-02 |
| Efficiency | typed, or uploaded series | yes | yes, series not used for CO2: E1-06 |
| Load factor per period | typed | yes | yes, constant loads skipped: E1-08 |
| Months billed | the modelled hours | flag not shown | only by modelling 12 months: E1-07 |

Whether these inputs survive save, copy and import was not checked.

## Owner choices

1. **Total system cost (E1-05).** (a) Recommended: keep the total as it is, name CO2 payments and unserved energy on their own
   lines beneath it, and show the optimised cost as their sum; no past figure changes. (b) Include both in the total: one number,
   but a penalty for unserved energy is not money paid. (c) Only correct the hint.
2. **Demand charge on a short horizon (E1-07).** (a) Recommended: scale the charge by 12 / months modelled when the horizon is weighted
   to a year, and say so on the page; sizing then sees a full year, assuming other months peak alike. (b) Refuse to size with a
   monthly charge unless 12 months are modelled. (c) Keep it and show the warning.

## Not checked

Frequency (island) rows; `eh_ammonia_staged` rebuild (on/off decisions); a binding ratchet, falling tiers, volume tiers, contracted capacity,
group connections and physical contracts in the solve; network security (N-1) runs and firm power; hourly clean-energy share; reserve
products; fuel curves; yearly import caps; a binding limit on unserved energy; yearly load growth rates; typical-period
reduction; limits per build period; quadratic costs; line shadow prices; the energy-flow chart; what is handed on to load flow,
reliability and finance. Risk: a fault in any of these would not be seen here; the contract terms and
hand-offs matter most because they feed the finance case.
