<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-07 The minimum fault current takes cables at 80 °C, the cable check at 250 °C

Status: fix in #3204 (open), CABLE-TEMP-1
Rank: B
Size: S

**What.** IEC 60909-0 takes the conductor temperature at the end of the fault for the minimum current. The engine uses 80 °C for every line (`LINE_ENDTEMP_DEGREE`). The cable withstand check of the same study lets the same cable reach 250 °C (`K_FACTOR`, XLPE 90 to 250 °C). The minimum current is then too high, which is the unsafe side: a relay reads "sees the fault" on it.

20 kV bus behind one cable, grid 2,000 MVA minimum:

| Cable | Engine (80 °C) | At 250 °C | Engine too high by |
|---|---|---|---|
| 2 km, 0.0754 Ω/km | 10.42 kA | 10.18 kA | 2 % |
| 5 km, 0.32 Ω/km | 4.61 kA | 3.35 kA | 38 % |
| 10 km, 0.32 Ω/km | 2.56 kA | 1.77 kA | 45 % |

Both columns are from an own calculation; the first equals the engine. 250 °C is the upper end: a fast relay never lets the cable get that hot, and the real value lies between the two.

**Who sees it.** `ikss_min_ka` in the short-circuit table, the relay check in the island, grid strength and voltage-dip figures built on the minimum case. The planning study lists the 80 °C among its assumptions; the campus study does not.

**Line.** `gridspine/static/shortcircuit.py:55`, `gridspine/ingest/campus.py:817`.

**Owner choice.**
1. (Recommended) Temperature from the fault itself: the adiabatic rise from 90 °C over the clearing time the study already has, capped at 250 °C. Physically right and uses data already there.
2. 250 °C for every cable. Always on the safe side, but may report relays as blind that are not.
3. Keep 80 °C, show it beside the figure and let the user change it.

**Test.** The table above.
