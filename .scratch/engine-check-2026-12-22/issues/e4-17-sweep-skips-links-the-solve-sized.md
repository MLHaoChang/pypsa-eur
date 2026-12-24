<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-17 — The outage sweep leaves out a link whose size the solve chose, and does not say so

Status: done (branch claude/sweep-counts-what-was-built)
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/` unless they start elsewhere.

**What is wrong.** The sweep reads a link's typed size only. A link that starts at 0 MW and is sized by the solve is dropped, unnamed.

**Reproduction.** `repro/e4c/e4c_small.py`: one cable to a 50 MW load, outage rate 1 %, 3,000 EUR/MWh.

| Cable | Sweep | Right |
|---|---|---|
| 50 MW typed | 4,380 MWh, 13.14 million EUR a year | 0.01 x 8,760 x 50 = 4,380 MWh |
| Sized by the solve, 50 MW | **no row, nothing named as left out** | 4,380 MWh |

**Who sees it.** The failure-mode list and the study's top failure modes: the site's worst one can be missing. With no other link the study says "no Link carries occurrence data", which is not so. The class A screening reads the solved size (`copt.py:425`) and lists such units. No link is extendable in the three templates run.

**Line at fault.** `sweep.py` `class_b_scan`: `cap = float(links.at[name, "p_nom"])`.

**Fix.** Read the size with the same helper as `copt.py` (solved size when extendable). Name each link left out, with its reason.

**Test.** The two cables give the same row; a link the solve left at 0 MW is named as not built.
