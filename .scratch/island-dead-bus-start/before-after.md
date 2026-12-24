<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Start from a dead bus: before and after

Only the two data centre templates have this scenario (`ups_bridged`). Failing hours, on the templates' saved results:

| Template | Year | Hours | Before | Hour's own load | and exact booking | and the battery (this change) |
|---|---|---|---|---|---|---|
| `eh_datacenter_staged` | 2027 | 168 | 168 | 0 | 0 | 0 |
| `eh_datacenter_staged` | 2030 | 168 | 168 | 56 | 9 | 0 |
| `eh_datacenter_staged` | 2035 | 168 | 168 | 69 | 9 | 0 |
| `eh_datacenter` | 2030 | 168 | 0 | 0 | 0 | 0 |

The two middle columns come from a prototype, the last one from the code. The stored energies of the ride-through batteries were worked out from the saved charge with 95 % efficiency, because the saved tables are older than the columns the solve now writes.

- Time until the first block, one unit out: 30 s (2027), 35 s (2030), 45 s (2035 and the single-year template). The UPS lasts 627 s, after 5 % discharge loss; 600 s are stated.
- In 18 hours (9 in 2030, 9 in 2035) the start rests on the ride-through battery. In hour 158 of 2030 (34.09 MW) gensets (33.52 MW) and battery (0.57 MW) are exactly enough: 0.0 MW to spare.
