<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-34 In a relaxed plan, an on/off unit of chosen size never runs

Status: ready-for-agent
Rank: A proposed (wrong plan without a warning, with default values; GK A confirms)
Found by: the builder of E1-32; reproduced by the coordinator on PyPSA 1.1.2

In a relaxed plan (linearised unit commitment), an on/off unit whose size the solve chooses, without modules, stays at 0 when its start and stop cost the same. Both are 0 by default. The library writes the row `com-p-current` with a size of 0, so `p <= 0`.

**Case:** load 5 MW for 3 hours, unit at 1 EUR/MWh and 1 EUR/MW, bought power at 100 EUR/MWh.

| Start cost | Stop cost | Relaxed | Total cost | Size |
|---|---|---|---|---|
| 0 | 0 | yes | 1,500 | 0 |
| 5 | 5 | yes | 1,500 | 0 |
| 5 | 0 | yes | 20 | 5 MW |
| 0 | 0 | no | 20 | 5 MW |

**Do:** check newer releases of the library first. Correct the rows as E1-32 does, for generators and links, including process units. Check the neighbouring rows of the same tightening (`com-p-before` and the ramp rows) for the same mix-up.

**Done when:** all four rows of the table cost 20; random cases with a chosen size are never worse than the best exact on/off plan; a scan names every template and project path that solves relaxed with such a unit; the nine templates are compared before and after.
