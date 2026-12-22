<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-11 — A staged plan passes on its average year while most of its years miss the goal

Status: needs-triage
Rank: A (verdict), if the owner confirms that the goal holds for each year
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/`.

**What is wrong.** The hours of all stages are added and compared with goal x years. A good early stage pays for a bad later one, and the verdict does not say so.

**Reproduction.** `repro/e4/e4_11_stages.py`: goal 3 h/yr, stages of 5 and 10 years.

| Stage | LOLE in each of its years |
|---|---|
| 2030, 5 years | 0 h |
| 2035, 10 years | **4.38 h** |
| Shown | 2.92 h/yr, **pass** |

By hand: 0.0005 x 8,760 = 4.38 h; 4.38 x 10 / 15 = 2.92 h. The engine's own per-stage hours (43.8 h over 10 years) agree.

**Who sees it.** "Goal reached" of every staged study, and the loops that stop on it (read). I found no screen that sets the stage's hours against the goal (searched, not opened).

**Line at fault.** `eh_study.py:690` `certification_verdict` gets the horizon's sum; `by_period` is stored beside it.

**Fix.** Pass only if every stage passes; show the worst stage and its year. Loops cut on the failing stage.

**Test.** The table above reads "fail" for 2035.
