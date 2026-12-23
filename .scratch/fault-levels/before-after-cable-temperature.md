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

`eh_ipp_hybrid` could not be compared: its solve is refused in the test setup (`validation_failed`). It has no island data and no relays.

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
