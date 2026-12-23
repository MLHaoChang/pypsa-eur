<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-06: before and after, motors in the fault current

Old code: `claude/fault-cable-temperature`. On the grid, every unit installed. 23 December 2026.

Only the concentrator states motors (three mills of 6 MW, direct on line). The other templates state none, so no number of theirs moves.

| `eh_concentrator_staged` | Maximum before (kA) | after | Peak before | after | Minimum |
|---|---|---|---|---|---|
| GRID, 110 kV | 1.538 | 1.918 | 3.006 | 4.153 | 0.787, unchanged |
| SITE, 33 kV | 4.467 | 6.912 | 8.468 | 14.505 | 1.916, unchanged |

By hand: 6 MW / 0.85 = 7.06 MVA; 1.1 x 6 x 7.06 / (sqrt(3) x 33 kV) = 0.815 kA a mill, 2.445 kA for three.

- No template has a switchgear rating on these buses, so no verdict changes.
- #3117 turns the mills into variable-speed drives. Nobody says whether they feed back, so they then count 0 at the low end and 1.22 kA at SITE at the high end.

## Both ends (owner, MOTOR-RANGE-1)

Low end: the stated motors. High end: also the rest of every load as motors, 6 x rated current, except IT load behind a UPS.

| Template, bus | Maximum, low to high (kA) | Peak, low to high (kA) |
|---|---|---|
| `eh_datacenter`, DC_MV 33 kV | 15.18 to 17.30 | 38.76 to 44.18 |
| `eh_datacenter`, IT_BUS 11 kV | 23.32 to 24.88 | 61.27 to 65.37 |
| `eh_datacenter_staged`, DC_MV 33 kV | 12.81 to 14.93 | 32.63 to 38.04 |
| `eh_datacenter_staged`, IT_BUS 11 kV | 21.36 to 23.17 | 55.82 to 60.59 |
| `eh_microgrid`, ISLAND 11 kV | 14.82 to 18.56 | 32.66 to 41.51 |
| `eh_microgrid_staged`, ISLAND 11 kV | 17.33 to 22.44 | 36.21 to 48.28 |
| `eh_concentrator_staged`, SITE 33 kV | 6.91 to 9.09 | 14.51 to 19.89 |

The table is the last year of each template. A load or a UPS counts from the year it is built: `eh_concentrator_staged` has 4.48 to 6.13 kA at SITE in 2027 and 5.58 to 7.23 kA in 2030, without its third mill and the later flotation. A UPS carries its loads up to its own rating; in the data centres that is the whole IT load.

No template has a switchgear rating here, so none has a verdict to move. A test site has each one: a 20 kV bus, 57.74 kA from the grid, one load of 10 MW, which gives 2.24 kA as motors.

| Rating above the grid's 57.74 kA | Load says | Verdict |
|---|---|---|
| 0.1 kA below it | nothing | fail |
| 0.1 kA | nothing | not decided |
| 2.25 kA | nothing | pass |
| 0.1 kA | `motors_total_kw: 0` | pass |
| 1.36 kA | one motor of 6 MW | not decided: the other 4 MW are open |
| 1.36 kA | one motor of 6 MW, 6 MW in all | pass |
