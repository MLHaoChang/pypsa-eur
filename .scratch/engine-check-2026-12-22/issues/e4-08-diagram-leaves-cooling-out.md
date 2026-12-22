<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-08 — The data-centre reliability diagram leaves the cooling load out

Status: needs-triage
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/`.

**What is wrong.** The supply has to carry only the loads on the bus tagged critical, which is the IT load. Cooling (8 to 14 MW) sits on the medium-voltage bus, so the diagram treats it as shed in an outage. The template's island file marks cooling as critical, and the same diagram takes the cooling plant itself as needed.

**Reproduction.** `repro/e4/e4_07_08_diagram.py`. The import (39.8 MW) covers IT alone (37.9 MW) but not IT with cooling (43.2 to 51.5 MW), so grid and gensets are not backups for each other.

| Load that must be served | Downtime |
|---|---|
| Engine: IT only | **48.3 h/yr** |
| IT and cooling, every state of import, gas line and gensets | 64.0 h/yr |
| The same, sampled | 64.7 h/yr |

The gensets alone (40 MW) carry IT, never IT with cooling. Batteries are not credited in either figure, as the diagram states.

**Who sees it.** Availability, downtime and FMECA of the data-centre templates; the mix verdict's availability goal. The table does not say that cooling is left out.

**Line at fault.** `rbd.py:477` `_critical_peak` and its caller, `source_demand`.

**Fix.** Owner's choice, see the area file. Recommended: the supply must carry every load the island file marks critical, each hour's sum; the feeders keep the load of their own bus. Fuel pools must then be conditioned exactly (`bop.fuel_pool` counts a partly available pool as nothing, which would read far too pessimistic here).

**Test.** 64.0 h/yr by enumeration.
