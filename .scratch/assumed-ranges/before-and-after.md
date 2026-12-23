<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The nine templates before and after the assumed failure data

Measured on 23 December 2026 with the reliability study, "before" on the branch without the new values, "after" with them. The gas supply line does not fail in either (E4-42).

**Before and after, all nine templates.** Hours without electricity a year, 100,000 draws per figure, with the 95 % range. Two independent random seeds (20261 and 77003), the second behind the slash.

| Template | Goal | Before | Good case | Bad case | Verdict before → after |
|---|---|---|---|---|---|
| Microgrid | 3 | 2.15 (2.08 to 2.22) / 2.09 (2.02 to 2.15) | 1.95, exact | 12.4 (11.7 to 13.2) / 12.4 (11.7 to 13.1) | reached → **not decided** |
| Microgrid, staged | 3 | 1.96 (1.95 to 1.97) / 1.96 (1.95 to 1.97) | 1.95, exact | 6.7 (6.6 to 6.8) / 6.8 (6.7 to 7.0) | reached → **not decided** |
| Data centre | 3 | 35.3 (34.4 to 36.1) / 36.1 (35.2 to 37.0) | 35.1 (32.9 to 37.4) / 37.2 (34.8 to 39.5) | 191 (185 to 196) / 190 (184 to 195) | missed → missed |
| Data centre, staged | 3 | 27.2 (25.6 to 28.8) / 27.8 (26.2 to 29.4) | 26.2 (24.3 to 28.2) / 28.2 (26.2 to 30.2) | 153 (148 to 158) / 157 (153 to 162) | missed → missed |
| Hydrogen hub | none | 2.88 (2.66 to 3.10) / 3.03 (2.80 to 3.26) | 3.62 (3.15 to 4.08) / 3.62 (3.16 to 4.08) | 20.2 (19.0 to 21.3) / 20.5 (19.3 to 21.7) | no goal |
| Hydrogen hub, staged | none | 0.22 (0.20 to 0.25) / 0.24 (0.22 to 0.27) | 0.55 (0.50 to 0.59) / 0.53 (0.48 to 0.57) | 6.2 (6.0 to 6.4) / 6.4 (6.2 to 6.7) | no goal |
| Ammonia, staged | none | 0.33 (0.31 to 0.35) / 0.35 (0.33 to 0.37) | 0.43 (0.40 to 0.47) / 0.44 (0.40 to 0.48) | 3.4 (3.3 to 3.6) / 3.5 (3.4 to 3.7) | no goal |
| Concentrator, staged | 3 | 0 / 0 | 0 / 0 | 0 / 0 | reached → reached |
| Hybrid plant | none | no electricity demand, so no figure | – | – | no goal |

- **What decides "not decided":** on both microgrids the hospital feeder. On the one-year one the three diesels matter too. On the staged one it is close: with the feeder at its good end and everything else at its bad end, the site is at about 2.8 h/yr with the first seed and 3.0 with the second (worked out from the row: bad case minus 5.83 plus 1.95), for a goal of 3. So the result says "That can settle it" with one seed and "That alone may not settle it" with the other.
- **The bad case of the two microgrids contains the feeder's bad end**, 5.83 h/yr, which already misses the 3 h/yr by itself. The good case is almost only the feeder's good end, 1.95 h/yr.
- **Worked out by hand, not simulated:** the feeder's 1.95 and 5.83 h/yr. The simulation adds them to its own hours. They rest on 0.0208 failures a year of 93.5 h, and 0.0317 of 183.8 h.
- **The data centres** miss their goal in the good case too, so no assumed value decides there.
- **The concentrator's 0** covers its 3 MW of site services only: its solar park (40 MW) and battery (80 MWh) carry them in every draw while the connection is out. Lost production is not worked out. The connection's longest repair (1,396 h) is longer than the 1,030 h simulated at a time, so the 0 can come out too low; the result says so.
- The two seeds give the same verdict on every row, and no range reaches across a goal.

- **An example outside the templates:** the hospital of the site flow's tests (3 MW in 2027, 6 MW in 2030, three 2 MW diesels, goal 2 h/yr): 0.25 h/yr in the good case (0.04 to 0.45), 16.0 in the bad one (12.5 to 19.6), 20,000 draws.
