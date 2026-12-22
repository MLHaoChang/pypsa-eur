<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-16: The comparison site is held to the project's own climate target

Status: ready-for-human
Rank: A

The site "as it is today" is solved with the project's CO2 limit, renewable share or clean energy share. It cannot meet them, so it switches load off, and the project is credited with that load at 5 000 EUR/MWh.

**Reproduction.** `eh_microgrid` with a CO2 limit of 2 850 t a year (it emits 2 855 t without one). `bash .scratch/engine-check-2026-12-22/repro/e1b/run.sh co2_cap <folder>`; then the same with the limit cleared between the solve and the case: `run.sh co2_cap <other folder> "cfg.co2_limit_t_per_yr = None"`; `show_case.py` on both.

| | Engine | Limit on the project only |
|---|---|---|
| Load switched off at the comparison site | 4 171 MWh, 20 855 727 EUR a year | 0 |
| Diesel cost of the comparison site | 2 744 444 EUR | 3 851 074 EUR |
| NPV | 154 102 760 EUR | 2 036 502 EUR |
| Post-tax IRR | 212 % | 11.0 % |

Second route: without any limit the NPV is 1 653 691 EUR. A limit that changes the project's cost by 4 357 EUR cannot add 152 m EUR. 4 171.15 x 5 000 = 20 855 750.

A renewable share of 82 % does the same (NPV 189 m EUR). On `eh_h2_hub` a clean energy share of 97 % makes the case refuse with `baseline_not_established:infeasible` (`run.sh cfe`).

**Who sees it.** Anyone who sets one of these targets on a site that cannot meet it without the investment, which is the usual reason to set one. A note does appear, with the wrong cause: "cannot import all of its load: the load above its connection is shed". The CO2 limit is the cause: with it cleared, no load is switched off.

**Line at fault.** `services/results/baseline.py` `solve_baseline`: `attempt(copy.copy(cfg))`. Only the island rows are ever relaxed.

**Fix and test.** Owner choice, see `e1-handoff.md`. Test: the case above gives 2 036 502 EUR and names the target left out; without a target every template keeps its figures.
