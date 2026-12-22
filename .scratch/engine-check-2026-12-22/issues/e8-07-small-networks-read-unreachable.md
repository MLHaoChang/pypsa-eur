<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-07 (A): on a small network the coupling loop gives up after one solve and says "unreachable"

Status: needs-triage

**What is wrong.** The loop treats any energy cap under 1 MWh as "no shedding left to remove". On a microgrid an ordinary cap is under 1 MWh, so the first miss ends the search.

**Numbers** (case `c2`). The same network twice, the second with every MW divided by 1000:

| Load | Solves | Verdict |
|---|---|---|
| 100 MW | 8 | met at 60.8 per 10,000, LOLE 1.33 h (target 2 h) |
| 100 kW | 1 | **unreachable** |

Solving the 100 kW network directly at 50 per 10,000 gives LOLE 1.33 h (exact: 1.35 h), so the target is reachable. For a full year the rule bites below 100 MWh of demand at a cap of 100 per 10,000, and below 1,000 MWh (about 114 kW average) at 10 per 10,000.

Run: copy `harness/e8_adequacy_loops.py` to `pypsa-gui/backend/tests/test_zz_e8.py`, then `E8_CASE=<case> E8_OUT=<file> python -m pytest -q tests/test_zz_e8.py`. `harness/e8_exact_lole.py` is the second route: exact enumeration of the unit states, no app code.

**Line at fault.** `coupling.ENERGY_FLOOR_MWH = 1.0`, an absolute limit.

**Fix.** Make it relative to demand, or test that the plan really sheds nothing (`ens_mwh` about 0). Test: scaling every MW by 1/1000 leaves status and cap unchanged.
