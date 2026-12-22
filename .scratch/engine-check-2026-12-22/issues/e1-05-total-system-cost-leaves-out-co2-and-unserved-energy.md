<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-05: "Total system cost" leaves out CO2 payments and unserved energy but says it matches the optimised cost

Status: ready-for-human
Rank: A

The headline total omits two cost lines that the optimiser counts, and its hint says "Reconciles with the LP objective".

**Reproduction.** 10 MW gas plant (0.4 t/MWh), load 12 MW, CO2 at 100 EUR/t, unserved energy at 1 000 EUR/MWh. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-05).

| | |
|---|---|
| Engine | 4 380 000 EUR |
| Right | 25 404 000 EUR optimised: 4 380 000 energy + 3 504 000 CO2 + 17 520 000 unserved |

Second route: the solve's own objective.

**Who sees it.** Anyone who sets a CO2 price or has a shortfall: Capacity expansion page and headline card.

**Line at fault** (under `pypsa-gui/`). `backend/services/cost_totals.py` (`horizon_cost_cells`), `frontend/src/pages/results/CapacityExpansion.tsx:1037-1045`

**Fix and test.** Owner choice, see the area file. Test: shown lines add up to the shown total, and total plus named exclusions equals the objective.
