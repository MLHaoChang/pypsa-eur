<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Low and high end for every template machine without failure data of its own (ASSUMED-RANGE-1)

Status: read by GK A2 on 23 December 2026, for the owner. No template uses it yet.

Listed from the nine templates as they stand on master: every unit, link and store without an outage rate, plus the batteries, which use the app's 2 % and 24 h without a source, and the fuel cell and electrolyser, whose typed values have none either. "h/yr" = failures x hours per failure. "Observed" = failures seen in operation, for the high end. Exact quotes and weaknesses: `sources/mining.md`, `sources/stores.md`; wind: `../template-outage-data/published-values.md` on `claude/grid-connection-outage-data`.

## The rule for the bad end (GK A2, final, 23 December 2026)

One rule for every assumed line, machines and electrical parts. It replaces "highest rate with the longest repair, any source". Only machines in operation count; a test bench and staff estimates do not.

1. Sources with at least 10 counted failures or at least 10 machines that give a rate and hours, or the share of hours out over a year or more. Per source: its highest rate x its longest hours, or its share. The largest counts.
2. If there is none, but such a source gives a rate without hours: its highest rate x the longest hours any source observed.
3. If there is none of these either: the largest share or pair that any single source saw over at least a year.
4. Never better than today's value.
5. Nothing observed: no bad end, "not decided".

**Which step gives each bad end**

| Machine | Step | Counted in the source |
|---|---|---|
| Primary crusher | 1 | 11 failures |
| Grinding mill | 1 | 85 failures of two mills in two years |
| Flotation line | 4 | the two real cells had about 11 failures and give 40 h/yr, second-hand; the comparable separators' value stays |
| Ore stockpile with feeders and belts | 1 | 85 failures in the worse plant (44 belts, 41 feeders) |
| Battery | 1 | share of hours out of a whole fleet over two years |
| Fuel cell | 1 | 109 outages of 15 units |
| Ammonia synthesis | 1 | about 234 stops of 29 plants in three years; the loop alone lost at most 75 h/yr |
| Solar | 1 | share of hours out of 182 projects |
| Wind | 1 | about 690 failures, worked out from 92 turbines and 5 years |
| Hydrogen store with compressor | 3 | one station over its first 12 months |
| Electrolyser | 3 | one unit over one year |
| Diesel and gas engines | 1 | share of hours out of 203 engines over five years; hours from another survey |
| Gas turbine | 1 | share of hours out of 241 units over five years; hours from another survey |
| Combined cycle | 1 | worst of 21 turbines with heat recovery, 206 forced outages among them |

Left out: a ball mill in Chile with 60 failures (Aballay and Lillo 2020), because its hours are staff estimates; a 1 MW research battery that was out up to 33.8 % of a year, because step 1 already has a source.

The breaker, cooling and protection lines, same rule: `other-lines.md`. Diesel and gas engines, with failed starts and shared failures: `gensets.md`. Gas turbine and combined cycle: `gas-turbines.md`.

## A. Already in the app (`assumed_ranges.py`)

| Machine (templates) | Low end, a year x hours | High end, a year x hours | h/yr | Comparable machine and source | High end observed? |
|---|---|---|---|---|---|
| Primary crusher (concentrator) | 9.7 x 7.9 | 11 x 205 | 77 to 2,255 | Low: gyratory crusher, Peru, 3 years (Escalante 2016, PDF p. 123). High: crusher, DR Congo, one bad year (IJISRT 26SEP1403, p. 2668) | yes; planned stops are in it |
| Grinding mill (concentrator, three) | 14 x 2.4 | 28.5 x 22.6 | 34 to 644 | Two mills, Peru (Salazar 2024, tables 7 and 8, PDF pp. 65, 69) | yes; rate and hours from two years |
| Flotation line (concentrator, two) | 5.4 x 6.3 | 19.5 x 14.9 | 34 to 291 | Low: two flotation cells, Peru (Gamboa 2018, PDF pp. 20-21). High: four wet magnetic separators (Coelho 2023, PDF pp. 13-15) | yes, other machine |
| Ore stockpile with feeders and belts (concentrator) | 12 x 1.1 | 127.5 x 3.7 | 13 to 472 | Low: best feeder and belt, Chile (Venegas 2025, table 31, PDF p. 73). High: the worse of two bauxite plants, each part with the longer repair time of the two (Barabady 2005, table 4, PDF p. 75) | yes |
| Battery (all nine) | 2 x 5 | 8 x 126 | 10 to 1,008 | 50 MW battery, Australia (Wallgrove reports 2 and 3, PDF pp. 26, 30); hours of the high end from California's fleet (Lumen, PDF p. 36) | yes; rate and hours from two sources |
| Fuel cell (hydrogen hub) | 3.2 x 67 | 2.8 x 1,687 | 212 to 4,761 | Best and worst of 15 units (DOE/ORNL database, table 4.5, PDF p. 35) | yes; waits for parts are in it |
| Ammonia synthesis (ammonia) | 2.69 x 16 | 2.69 x 53.5 | 43 to 144 | Indian ammonia plants, 2008 to 2020 (Goswami and Nand 2021, tables 2 and 4, PDF pp. 2-3) | yes, for whole plants at steady load |

## B. New

| Machine (templates) | Low end, a year x hours | High end, a year x hours | h/yr | Comparable machine and source | High end observed? |
|---|---|---|---|---|---|
| Solar, per inverter (all nine) | 0.33 x 9 | 0.61 x 776 | 3 to 473 | Low: 132 inverters of a 46 MW plant, waits for spares left out (Politecnico di Torino 2021, table 3, pp. 9-10). High: the worst in ten of 182 US solar projects of 0.06 to 11 MW, 1,113 project years: inverters running 94.6 % of the sunny hours, so 5.4 % out (Chang, Moghtader, Mullaney, Grenko, VDE Americas, "An Evaluation of Operational PV Inverter Availability", PV Performance Modeling Collaborative 2025, poster, bar chart of the projects). The poster gives no failure rate or repair time: 0.61 a year is the older Sandia survey's (Maish et al., reported in Lubin 2012, OSTI 1050523, PDF p. 9), the hours are worked out from the 5.4 %, and for a park only the 5.4 % counts. | yes; every cause of standstill counts, not only failures; a fifth of the hours has no data |
| Wind, per turbine (hydrogen hub, microgrid, ammonia, hybrid) | 1.9 x 14 | 1.5 x 158 | 27 to 237 | Low: 241 turbines, Germany 1993-2006. High: 92 turbines, Finland 2000-2004 (Faulstich et al., table 2, PDF p. 4) | yes; published for this machine |
| Hydrogen store with compressor (hydrogen hub, ammonia) | 7.4 x 14 | 2.1 x 1,008 | 104 to 2,117 | Low: compressor and store share of the downtime of 26 filling stations (H2ME D5.38, slides 10, 12), divided over the failures of one test compressor (NREL tv019, slide 7). High: one station out 24 % of its first 12 months (ATCO, PDF p. 6), six weeks for parts per stop (NREL tv019, slide 10) | hours out yes, for the whole station; planned stops may be in them; wait for parts from the test site |
| Electrolyser (hydrogen hub, ammonia) | 7.3 x 48 | 2 x 1,460 | 350 to 2,920 | Low: the app's own assumption (4 %, 48 h), no source. High: out four months of 2022, two of them for one diode (Jemena, PDF pp. 4, 16, 18) | yes, first year of a pilot |
| Transformer on the site, no spare (data centres) | 1/65 x 1,178.5 | 0.0283 x 3,311 | 18.1 to 93.7 | As in the grid connection: `grid-connection.md` | yes; the hours are worked out from the share out |
| Hospital feeder, 1 km of cable and two terminations (microgrids) | 0.0208 x 93.5 | 0.0317 x 183.8 | 1.95 to 5.83 | `other-lines.md`, feeder cable | yes |

The one other electrolyser seen in operation was down 9 % of a year with planned stops in it (SunLine, PDF p. 25). That is no good end: too bad a good end could call a goal missed that is reached.

**Solar parks and wind farms** are one unit in the templates, while the sources count one inverter or turbine. The reliability run draws how many machines of the park are out, hour by hour: each step some of those out are repaired and some of those running fail. That is exact for any number of machines, and the number is taken from the park's size in each stage. On average a park is out 2.7 % (wind) and 5.4 % (sun) at the high end. The capacity table (COPT) keeps a simpler form and says so on the row: ten machines or more at that average share in every hour, fewer as one block. The park's own transformer and cable are not counted.

## Which of these can change a verdict today

The reliability goal counts hours without **electricity**. Checked in the simulation of each template (unit list of `sampled_fleet`, 23 December):

| In the simulation | Not in it |
|---|---|
| solar, wind, batteries, public grid and connection, diesel and gas engines | crusher, mills, flotation, stockpile, electrolyser, ammonia synthesis, hydrogen store, ammonia tank, and the fuel cell unless the user counts it as backup |

So the ranges of the second group change no verdict. They count only when a goal for lost production is simulated, which the app does not do yet. In the first group the solar and wind ranges and the grid matter most: without them every template that has them is "not decided" once a machine without data can no longer count as never failing.

## C. No range

| Unit | Why |
|---|---|
| Ammonia tank (ammonia) | nothing observed for a high end, so "not decided" wherever its outage would count; today it does not (below) |
| Public grid (hydrogen hub, microgrid, ammonia, concentrator, hybrid) | the grid connection PR sets the measured value that the data centre already uses |
| Subsea cable (microgrid) | normally open, carries nothing in the study |
| Concentrate shed (concentrator) | a building; no machine is modelled in it |
| Mine (concentrator), bought and lost ammonia, lost concentrate | the feed and the bookkeeping of the study, not machines |
| Diesel and gas engines | typed values without a source, but published ones exist (Bollen 93-E-276, pp. 71, 75), so they are not a case for a range |

## Looked for and not read

Refused an automated download: P. Białek and P. Bielawski, "Failure analysis of refinery hydrogen reciprocating compressors", Diagnostyka 19(1), 2018, pp. 83-92, https://doi.org/10.29354/diag/82961 (21 compressors, about 20 years); "Condition-Monitoring-Based Reliability and Profit Optimization of PEM Electrolyser: A Multi-State Semi-Markov Approach with Derated Operation and Logistics Delay", preprint of 28 September 2026, not peer-reviewed, https://www.preprints.org/manuscript/202609.2577/v1 (three years of maintenance records of a pilot electrolyser; the site refuses the page, so its authors are not named here), Bern 2022 (1,195 rooftop systems), Brissaud 2025 (Jupiter 1000). The refinery and electrolyser papers fit better than what stands above; someone with access could settle both rows.
