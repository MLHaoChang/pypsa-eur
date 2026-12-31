<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-06 — "No filter needed" while the harmonic voltage limits fail

Status: done (#3358); merged 2026-12-25, checked against master 2026-12-30
Rank: A
Area: E6

## What is wrong

The filter design starts from, and is judged on, current distortion and resonance. It never reads the grid code's harmonic voltage limits. It can say no filter is needed, or choose one, while the voltage screen of the same run fails.

## Reproduction

`repro/e6/e6_06_filter_voltage.py` (run from its own folder with `PYTHONPATH` = `pypsa-gui/backend` and the repo root).

250 MVA, 40 MVA drive, EU profile. In %.

| Case | Filter verdict | Harmonic voltage |
|---|---|---|
| Spectrum 5th 3.9, 7th 2.0 | no filter needed | fails at orders 5 and 7 |
| Spectrum 14 / 7 / 4 / 3 | 10 Mvar chosen, TDD 4.10 | 7th 3.09 (2), 11th 3.46 (1.5), 13th 3.17 (1.5), THD 5.79 (3) |

Limits in brackets. First case: the engine's voltage screen and hand value h·S/S_sc agree. Second case: hand nodal solve, whose TDD matches the engine's 4.10.

## Who sees it

Campus filter block ("No filter needed: the scan and IEEE 519 pass."), schedule line "none needed", filter price.

## Line at fault

`gridspine/static/harmonic_filter.py` 598 (`_triggers`), 617 (`design`), 811 (`_judge`); `pypsa-gui/backend/services/equipment_schedule.py` 738.

## Fix

Trigger on, and judge by, the profile's per-order and THD voltage limits as well. Until then the text must say voltage was not judged and point to the failing row.

## Test

Neither case may read "no filter needed" or "chosen" while a voltage limit is exceeded. It fails today, so it stays out of the suite.

## As built

With E6-02. The grid code's per-order and THD voltage limits now trigger a design and judge every candidate, with the measured background when there is one. The site behind the connection point is taken as one impedance per capacitor state, so its cables and capacitor banks are in the voltage. A background that is over a limit alone buys no filter and is named as the cause. No voltage limits, or a background measured at some of the orders only, reads "not judged".

Open: the current limits do not see the current that the site's own capacitor banks amplify; the resonance clearance covers that.
