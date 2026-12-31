<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-07 and E2-08: before and after

Old code: the island relay branch (#3142). Same prepared campus and hours for both. 23 December 2026.

## The nine templates

No template has a relay, and only the two microgrids have a cable (10 m to the hospital). Nothing else moves, and no maximum does. No template has a bus of 1 kV or below in the campus, so E2-08 changes none.

| Template | Bus | Minimum before (kA) | after |
|---|---|---|---|
| `eh_microgrid`, `eh_microgrid_staged` (on the grid) | HOSPITAL | 11.9377 | 11.9376 |
| `eh_microgrid_staged` 2027 (island) | HOSPITAL | 4.5554 | 4.5553 |

`eh_ipp_hybrid` is compared on hand-set sizes (60 MW wind, 41.7 MW PV, 50 MW battery), because its solve is refused in the test setup (`validation_failed`). Its two buses are at 110 kV: minimum 15.7459 kA at the grid and 15.7436 kA at the site, the same before and after. It has no island data and no relays.

## One cable behind a 2,000 MVA grid, 20 kV

| Cable | Minimum before, 80 °C (kA) | Normal operation, 90 °C | End of the fault, 1 s |
|---|---|---|---|
| 2 km, 0.0754 ohm/km | 25.69 | 25.53 | 24.22 |
| 5 km, 0.32 ohm/km | 5.44 | 5.29 | 4.63 (15 % less) |
| 10 km, 0.32 ohm/km | 2.77 | 2.69 | 2.58 |

## A relay in the island, one 12.5 MVA genset, instantaneous

| Cable | Current before (kA) | after, the relay clears | after, the relay is blind (250 °C) |
|---|---|---|---|
| 5 km | 1.504 | 1.502 | 1.463 |
| 10 km | 1.342 | 1.337 | 1.255 |
| 20 km | 1.094 | 1.085 | 0.961 |

## The minimum factor up to 1 kV: 0.90 instead of 0.95

IEC 60909-0 has 0.90 at 10 % tolerance since its 2016 edition (sources: `e2-iec-factors.md` of the engine check). Compared on 23 December 2026 with this PR's head before the change.

**The nine templates:** every fault figure is the same, on the grid and in the island, because none has a bus of 1 kV or below (`eh_ipp_hybrid` on hand-set sizes, as above).

**A 20/0.4 kV transformer of 1 MVA (6 %) behind a 300 MVA grid, three-phase fault:**

| Fault at | Minimum before (kA) | after | Maximum (kA), unchanged |
|---|---|---|---|
| the 0.4 kV bus | 21.466 | 20.337 | 25.304 |
| behind 50 m of cable, 0.16 ohm/km | 11.896 | 11.270 | 15.011 |
| behind 200 m | 4.390 | 4.159 | 5.982 |

Each minimum is 5.3 % smaller. A relay set to pick up between the two figures read "sees the fault" and now reads blind.
