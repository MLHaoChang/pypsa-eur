<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-15 — The grid-loss test cuts one connection at a time, so a site with two connections passes

Status: ready-for-agent
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/` unless they start elsewhere.

**What is wrong.** The backup proof and the off-grid stress are meant to show the site without the grid. With two import links they run once per link and leave the other one supplying.

**Reproduction.** `repro/e4c/e4c_backup_proof.py` and `e4c_templates.py`: the shipped data centre, its 40 MW connection as it is and split into two of 20 MW. The site without the grid is the same in both.

| Case | One connection | Two connections | Right |
|---|---|---|---|
| Backup proof, gensets of 30 MW, 4 h | 54.6 MWh, fail | **0 MWh, pass** | 45.1 MWh with a full UPS, 54.6 with the UPS held; fail |
| Off-grid stress, whole year, critical load | 58,963 MWh | **0 and 0 MWh** | 59,559 MWh, summed by hour at the site bus (at most 1 % above the figure at the load) |

**Who sees it.** The Gensets, Batteries and Hybrid rows of the backup assessment; the study's critical-load (DtC) stress, its report table; the microgrid run's rule "no critical load is shed on island", which passes at 0 MWh. The shipped templates have one connection and are not hit.

**Line at fault.** `dtc.py`, `run_dtc_stress`: `for link_id in dtc.islanding_contingencies`. Callers that mean "the grid is gone": `dc_backup.py` `_proof`, `eh_study.py` `derive_dtc_config`. `run_dtc_planning` has the same loop.

**Fix.** One contingency that cuts every import link together, named so. Keep the single-link runs as extra rows only if wanted, under their own name. The run budget counts one contingency, not one per link.

**Test.** Splitting a connection changes neither the unserved energy nor the verdict.
