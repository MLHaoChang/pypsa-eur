<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-14: The investment case buys plant the site already has

Status: ready-for-human
Rank: A

An asset with a start size and a purchase price is charged at its full final size, while the comparison site keeps the start size for free.

**Reproduction.** Shipped template `eh_h2_hub`, unchanged: the fuel cell starts at 10 MW and ends at 10 MW. `bash .scratch/engine-check-2026-12-22/repro/e1b/run.sh h2_as_shipped <folder>`, then `run.sh fuelcell_sunk <folder>` (the same fuel cell typed as owned), then `show_case.py` on both files.

| | Engine | Right |
|---|---|---|
| Fuel cell added | 0 MW | 0 MW |
| Fuel cell purchase | 7 346 917 EUR (10 MW x 734 691.7) | 0 EUR |
| NPV | -1 837 033 EUR | +6 411 960 EUR |
| Post-tax IRR | 6.69 % | 8.16 % |

Second route: `services/results/baseline.py` states that the comparison "removes exactly what the case charges capex for"; it keeps these 10 MW and their fixed cost (367 346 EUR a year on both sides). The staged twin of the template types the same fuel cell at a price of 0. The solve's operating figures are the same in both runs.

**Who sees it.** Everyone who opens the investment case of the hydrogen hub, and anyone who types a price on an asset that may grow from an existing size. The verdict changes sign.

**Line at fault** (under `pypsa-gui/backend/`). `services/results/finance_case.py` `_capacity` and `_parts`: price x whole `p_nom_opt`.

**Fix and test.** Owner choice, see `e1-handoff.md`. Test: an asset with start size 10 and final size 10 has capex 0; with final size 14 it has 4 x the price; one starting at 0 is unchanged.
