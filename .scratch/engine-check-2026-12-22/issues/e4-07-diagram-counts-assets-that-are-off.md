<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-07 — The reliability diagram counts an import or genset that is switched off or closed

Status: ready-for-agent
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/`.

**What is wrong.** The reliability diagram reads the size of each asset only. It ignores the on/off flag and, for the import and the feeders, the availability (`p_max_pu`), so a normally open tie counts as full supply. Build year and lifetime are not read either (code read, not run).

**Reproduction.** `repro/e4/e4_07_08_diagram.py`, data-centre template.

| Case | Engine | Right |
|---|---|---|
| As shipped, IT load only | 48.28 h/yr | 48.28 (every state) |
| Import switched off | **48.28** | 1,045.9 (every state); 1,045.8 (engine, import deleted) |
| Import normally open (`p_max_pu` 0) | **48.28** | 1,045.9 |
| Four gensets switched off | **48.28** | 63.8 (every state) |

The Monte Carlo drops the switched-off gensets correctly, so the two pages disagree.

**Who sees it.** Availability and downtime in the mix verdict and the study chain, the reliability block table, the FMECA with its single points of failure and euros. The availability of a tie is an ordinary form field; the on/off flag is reached by bulk edit and import.

**Line at fault.** `rbd.py:664`, `:672`, `:734`, `:770` (`solved_capacity(row)` alone; `_step_up_branches` does read `p_max_pu`).

**Fix.** Take capacity from `activity.ActivityContext` as the Monte Carlo does, times the lowest `p_max_pu` (`s_max_pu`); list a dropped asset under "not credited" with its reason. One diagram per period, joined to #3080 slice 2.

**Test.** The table above.
