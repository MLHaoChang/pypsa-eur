<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-07: One modelled week pays one month of demand charge for the whole year

Status: ready-for-human
Rank: A

When a representative week is weighted to a full year, energy is counted for 12 months and the monthly demand charge for one.

**Reproduction.** 10 MW constant import, 12 EUR/kW per month, one week weighted to 8 760 h. Run `PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py` (case e1-07).

| | |
|---|---|
| Engine | 120 000 EUR per year |
| Right | 1 440 000 EUR per year |

Second route: an independent LP on a varying load. Charging one month gives the engine's 4 990 899 EUR and no battery; charging 12 gives 6 394 893 EUR and a 2.27 MW battery.

**Who sees it.** Anyone with a demand charge on a short horizon. The backend sends `demand_months_not_established`, but no frontend code reads it and the solve log has no line. The finance case refuses the same item by an owner rule, so sizing and finance differ.

**Line at fault** (under `pypsa-gui/`). `backend/services/commercial/lp_bindings.py` (`_demand_spec`, `add_demand_terms`)

**Fix and test.** Owner choice, see the area file. Test: the case above, and unchanged results for 12 modelled months.
