<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-08 — The flicker row credits battery power that has no energy behind it

Status: needs-triage
Rank: A
Area: E6

## What is wrong

The flicker row takes the whole MW rating of the batteries and UPSs off the GPU swing. It does not check the energy left after the backup duty. The smoothing screen on the same card does check it, and says nothing is covered.

## Reproduction

`repro/e6/e6_08_flicker_battery.py` (run from `pypsa-gui/backend` with `PYTHONPATH` = that folder and the repo root).

Data-centre template, 1000 MVA, limit Pst 0.6. Swing 23.4 MW plus 3.6 MW oscillation.

| Storage | Left for smoothing | Smoothing screen covers | Flicker row | By hand with that coverage |
|---|---|---|---|---|
| 0.1 h | 80 MW, 0 MWh | 0 of 27 MW | 0.340 **pass** | **1.189 fail** |
| 4 h | 80 MW, 146 MWh | 27 of 27 MW | 0.340 pass | 0.340 |

The 4 h case, where both agree, checks the hand formula. Second route: on the 0.1 h card the ramp and oscillation rows show no improvement from the battery.

## Who sees it

Readiness card, flicker row.

## Line at fault

`pypsa-gui/backend/services/adequacy/grid_readiness.py` 1184 (passes `_reserve(…)["mw"]` alone).

## Fix

Pass the smoothing screen's residual step and amplitude (`after_mitigation`) instead of the MW rating.

## Test

With 0 MWh left, the flicker row equals the row without a battery. It fails today, so it stays out of the suite.
