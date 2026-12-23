<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Low and high end for every template machine without failure data of its own (ASSUMED-RANGE-1)

Status: proposal, for GK A2 to read. No template uses it yet.

Listed from the nine templates as they stand on master: every unit, link and store without an outage rate, plus the batteries, which use the app's 2 % and 24 h without a source, and the fuel cell and electrolyser, whose typed values have none either. "h/yr" = failures x hours per failure. "Observed" = failures seen in operation, for the high end. Exact quotes and weaknesses: `sources/mining.md`, `sources/stores.md`; wind: `../template-outage-data/published-values.md` on `claude/grid-connection-outage-data`.

## A. Ends chosen by GK A2, in `assumed_ranges.py`

| Machine (templates) | Low end, a year x hours | High end, a year x hours | h/yr | Comparable machine and source | High end observed? |
|---|---|---|---|---|---|
| Primary crusher (concentrator) | 9.7 x 7.9 | 11 x 205 | 77 to 2,255 | Low: gyratory crusher, Peru, 3 years (Escalante 2016, PDF p. 123). High: crusher, DR Congo, one bad year (IJISRT 26SEP1403, p. 2668) | yes; planned stops are in it |
| Grinding mill (concentrator, three) | 14 x 2.4 | 28.5 x 22.6 | 34 to 644 | Two mills, Peru (Salazar 2024, tables 7 and 8, PDF pp. 65, 69) | yes; rate and hours from two years |
| Flotation line (concentrator, two) | 5.4 x 6.3 | 19.5 x 14.9 | 34 to 291 | Low: two flotation cells, Peru (Gamboa 2018, PDF pp. 20-21). High: four wet magnetic separators (Coelho 2023, PDF pp. 13-15) | yes, other machine |
| Ore stockpile with feeders and belts (concentrator) | 12 x 1.1 | 127.5 x 3.3 | 13 to 421 | Low: best feeder and belt, Chile (Venegas 2025, table 31, PDF p. 73). High: bauxite plant (Barabady 2005, table 4, PDF p. 75) | yes |
| Battery (all nine) | 2 x 5 | 8 x 126 | 10 to 1,008 | 50 MW battery, Australia (Wallgrove reports 2 and 3, PDF pp. 26, 30); hours of the high end from California's fleet (Lumen, PDF p. 36) | yes; rate and hours from two sources |
| Fuel cell (hydrogen hub) | 3.2 x 67 | 2.8 x 1,687 | 212 to 4,761 | Best and worst of 15 units (DOE/ORNL database, table 4.5, PDF p. 35) | yes; waits for parts are in it |
| Ammonia synthesis (ammonia) | 2.69 x 16 | 2.69 x 53.5 | 43 to 144 | Indian ammonia plants, 2008 to 2020 (Goswami and Nand 2021, tables 2 and 4, PDF pp. 2-3) | yes, for whole plants at steady load |

## B. New proposals

| Machine (templates) | Low end, a year x hours | High end, a year x hours | h/yr | Comparable machine and source | High end observed? |
|---|---|---|---|---|---|
| Solar, per inverter (all nine) | 0.33 x 9 | 0.61 x 2,369 | 3 to 1,445 | Low: 132 inverters of a 46 MW plant, waits for spares left out (Politecnico di Torino 2021, table 3, pp. 9-10). High: an inverter failure every 1.65 years, worst system 83.5 % available (Sandia survey by Maish et al., reported in Lubin 2012, OSTI 1050523, PDF p. 9). Hours worked out from the two; inside the 19 to 173 days a repair took there | yes, small and old systems, second-hand |
| Wind, per turbine (hydrogen hub, microgrid, ammonia, hybrid) | 0.8 x 73 | 1.5 x 158 | 58 to 237 | Low: 723 turbines, Sweden 1997-2004. High: 92 turbines, Finland 2000-2004 (Faulstich et al., Table 2, PDF p. 4) | yes; published for this machine |
| Hydrogen store with compressor (hydrogen hub, ammonia) | 7.4 x 14 | 7.4 x 237 | 107 to 1,752 | Hours: compressor and store share of the downtime of 26 filling stations (H2ME D5.38, slides 10, 12); one station out 20 % of a year (SunLine, PDF p. 25). Rate: one test compressor (NREL tv019, slide 7), used only to divide the hours | hours yes, planned stops and dispensers in them; rate from a test site |
| Electrolyser (hydrogen hub, ammonia) | 5.5 x 144 | 2 x 1,460 | 788 to 2,920 | Low: down 9 % of a year, one named stop of 6 days (SunLine, PDF pp. 25-26). High: out four months of 2022, two of them for one diode (Jemena, PDF pp. 4, 16, 18) | yes; planned stops in the low end |
| Ammonia tank with cooling and pumps (ammonia) | 0.066 x 11 | 0.066 x 355 | 1 to 23 | Rate and low hours: screw compressor, pump and tank in buildings, added up (TM 5-698-5, PDF pp. 25-31). High hours: longest stop of a refrigeration compressor at an ammonia plant (Goswami and Nand, PDF p. 4) | hours yes, larger machine; rate of the ordinary case |

The low electrolyser end is worse than today's typed 4 % (350 h/yr): nothing observed supports 4 %. Its low end fails more often than its high end, with shorter repairs. The app orders the two ends by failures per running hour, so it would refuse this pair as it stands.

## C. No range needed

| Unit | Why |
|---|---|
| Public grid (hydrogen hub, microgrid, ammonia, concentrator, hybrid) | the grid connection PR sets the measured value that the data centre already uses |
| Subsea cable (microgrid) | normally open, carries nothing in the study |
| Concentrate shed (concentrator) | a building; no machine is modelled in it |
| Mine (concentrator), bought and lost ammonia, lost concentrate | the feed and the bookkeeping of the study, not machines |
| Diesel and gas engines | typed values without a source, but published ones exist (Bollen 93-E-276, pp. 71, 75), so they are not a case for a range |

## Open for GK A2

1. **Parks.** A solar park or wind farm is one unit in the templates, while the sources count one inverter or one turbine. As one unit, a single failure would take the whole park out. Proposal: take the expected share out of service off the park's output, and keep the unit itself from failing. The high end is then 2.7 % less wind and 16.5 % less sun.
2. **Electrolyser:** which pair, given the order rule. One way: 2 a year for both ends, 394 h and 1,460 h, so that both hours a year stay as observed.
3. **Hydrogen store and ammonia tank:** you left both without a class for want of an observed bad end. Is the high end above good enough, or do they stay "not decided"?
4. **Batteries** count by their average until E4-09, so their range hardly shows before it.

## Looked for and not read

Refused an automated download: Białek and Bielawski 2018 (hydrogen compressors of a refinery), preprint 202609.2577 (three years of maintenance records of an electrolyser), Bern 2022 (1,195 rooftop systems), Brissaud 2025 (Jupiter 1000). The refinery and electrolyser papers fit better than what stands above; someone with access could settle both rows.
