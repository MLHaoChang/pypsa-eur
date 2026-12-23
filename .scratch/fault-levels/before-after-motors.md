<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-06: before and after, the stated motors

Old code: `claude/fault-cable-temperature`. On the grid, every unit installed. 23 December 2026.

Only the concentrator states motors (three mills of 6 MW, direct on line). The other templates state none, so no number of theirs moves.

| `eh_concentrator_staged` | Maximum before (kA) | after | Peak before | after | Minimum |
|---|---|---|---|---|---|
| GRID, 110 kV | 1.538 | 1.918 | 3.006 | 4.153 | 0.787, unchanged |
| SITE, 33 kV | 4.467 | 6.912 | 8.468 | 14.505 | 1.916, unchanged |

By hand: 6 MW / 0.85 = 7.06 MVA; 1.1 x 6 x 7.06 / (sqrt(3) x 33 kV) = 0.815 kA a mill, 2.445 kA for three.

- No template has a switchgear rating on these buses, so no verdict changes.
- #3117 turns the mills into variable-speed drives. They then count half: 1.22 kA at SITE, assumed to feed back.
- The crusher, the flotation and the other loads have no motor data. The note beside a verdict names them.
