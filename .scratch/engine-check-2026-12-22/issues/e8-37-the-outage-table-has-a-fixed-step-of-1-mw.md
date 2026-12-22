<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-37 (A): the analytical shortfall hours use a fixed 1 MW step and are wrong on a small site

Status: needs-triage

Duplicate of E4-01. The fix is built on `claude/reliability-small-units`. The tables below stay as the reference.

**What is wrong.** The analytical outage table (COPT) counts capacity in steps of 1 MW. Capacity between two steps is split over both. On a site near or below 1 MW this gives shortfall hours that do not exist, or hides real ones.

**Numbers** (`harness/e8_copt_step.py`). Three units of 60 % of the average load each, 24 hours. Only the scale changes, so the hours must stay the same:

| Largest load | App | Exact |
|---|---|---|
| 1,250 MW | 0.541 h | 0.541 h |
| 125 MW | 0.524 h | 0.541 h |
| 25 MW | 0.486 h | 0.541 h |
| 6.25 MW | 0.527 h | 0.541 h |
| **1.25 MW** | **5.09 h** | 0.541 h |
| **0.125 MW** | **20.04 h** | 0.541 h |

It can also look too good. Three units of 3.3 MW that never fail, load 10 MW: short in all 24 hours, the app says 8.2.

Confirmed in two ways: every outage state enumerated without app code, and the app's own function with a step of a thousandth of the size, which gives 0.5413 h in every row.

Through the app's own page data (`harness/e8_small_site.py`), one site at two sizes:

| Site | Analytical | Monte Carlo |
|---|---|---|
| 100 MW | 0.158 h | 0.161 h |
| **100 kW** | **20.06 h** | 0.161 h |

The shipped templates tried are not affected: eh_microgrid, eh_microgrid_staged and eh_datacenter give the same hours at steps of 1, 0.1 and 0.01 MW. eh_h2_hub has no analytical result.

**Lines at fault.** `delta_mw=1.0` in `services/adequacy/copt_endpoint.py` and `services/adequacy/eh_stages.py`; the default in `copt.build_copt`, used by `mc_zonal.py`. `harness/copt_calculations.py` refuses any other step.

**Reach.** The analytical shortfall hours and energy, and the ranking of failure modes by lost energy. Loops and targets use the Monte Carlo, which is right at both sizes.

**Fix.** Choose the step from the fleet, for example the smallest unit divided by 100 with a limit on the table's length, and report it. Test: the first table.
