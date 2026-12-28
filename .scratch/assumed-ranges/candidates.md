<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Candidates for the good and the bad end (ASSUMED-RANGE-1)

Status: GK A2 chose the ends; they are in `services/adequacy/assumed_ranges.py`, which outranks this table. No template uses them yet.

Every source, page, machine, count and weakness: `sources/mining.md` and `sources/stores.md`; wind, solar and the whole ammonia plant: `../template-outage-data/published-values.md` on `claude/grid-connection-outage-data`. "Checked" = the page was read a second time by the builder. "h/yr" = failures x hours.

| Unit | Proposed good end | Proposed bad end (observed) | h/yr good to bad |
|---|---|---|---|
| Primary crusher | 9.7 a year, 7.9 h: one gyratory, Peru, 3 years, only causes of 1 h or more on average (Escalante 2016, PDF p. 123, checked) | 11 a year, 205 h: one crusher, DR Congo, one bad year, all stops (IJISRT 26SEP1403, p. 2668) | 77 to 2,256 |
| Mill | 14 a year, 2.4 h: two SAG mills, Peru; rate of 2022, hours of 2023 (Salazar 2024, PDF pp. 65 and 69, checked) | 28.5 a year (2023) with 22.6 h (2022, longest cause, two events; same tables, checked) | 34 to 644 |
| Flotation cell | 5.4 a year, 6.3 h: two cells, Peru, one year, second-hand (Gamboa 2018, PDF pp. 20-21) | 19.5 a year, 14.9 h: wet magnetic separators, four machines, 2 years, comparable class (Coelho 2023, PDF pp. 13-15, hours checked) | 34 to 290 |
| Stockpile with feeders and belts | 3.7 a year, 0.9 h: one feeder, Chile, 3 years (Venegas 2025, PDF p. 73) | 66 a year, 4.6 h: all belts of a bauxite crushing plant, 8 months (Barabady 2005, PDF p. 75, checked) | 3 to 304 |
| Concentrate shed | nothing | nothing | stays without data |
| Ammonia synthesis | hours only: 43 a year (Goswami and Nand 2021, Table 4, p. 3, checked) | hours only: 75 a year. Longest single stop 487 h, same document p. 4 | 43 to 75 |
| Hydrogen store with compressor | nothing usable | nothing usable: hours at small filling stations, planned stops included, no count | stays without data |
| Ammonia tank | 0.066 a year, 11 h: comparable building machinery, no wait for parts (TM 5-698-5, PDF pp. 25-31) | none: one 355 h stop of a much larger compressor, no rate | no bad end |
| Fuel cell | one failure in 2,696 h of running, 67 h: best of 15 units (DOE/ORNL database, Table 4.5, PDF p. 35) | one in 1,417 h, 1,687 h: worst of 15, waits for service and parts in it | 212 to 4,761 |
| Electrolyser | no rate | no rate: 9 % down with planned stops at one station; one stop of about 1,460 h waiting for a part | stays with today's 4 %, 48 h, assumed |
| Battery | 0 or 2 a year, 5 h: 50 MW, second half of 2022 (Wallgrove report 2, PDF p. 26, checked) | 8 a year, 40 h: same battery, first half of 2023, two of four stops were the transformer and a cable (report 3, PDF p. 30, checked) | 10 to 320 |

## What makes the choice hard

1. **"Highest rate with the longest repair, even from two sources" does not work between two kinds of log.** A log of every trip has 195 stops a year of 0.6 h for the same crusher whose breakdowns are 9.7 a year of 7.9 h. 195 a year with the 205 h of another crusher is more than four years out per year. The table above mixes sources only where both count breakdowns.
2. **The fuel cell survey counts running hours.** 6.2 failures in 8,760 running hours of 1,687 h each is more than a year. With the repairs in the calendar it is 2.8 a year, 54 % out.
3. **Most mining sources are student theses with one plant's log.** Each figure is "seen at one plant".
4. **Batteries:** California's fleet had 11.5 % forced outage in 2022-23 (Lumen for the CPUC, PDF p. 36), partial outages and some maintenance in it, no count. The bad end above (3.7 %) is not the worst seen.
