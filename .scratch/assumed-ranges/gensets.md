<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Diesel and gas engines: sources and a range

Status: chosen by GK A2 on 23 December 2026, for the owner. No template result with these values has been looked at. No code uses them.

Today, without a source: 5 % and 48 h for each 3 MW diesel engine (both microgrids), 3 % and 24 h for each 10 MW gas engine (both data centres).

## The range

| Machine | Good end, a year x hours | Bad end, a year x hours | Out of service, good to bad |
|---|---|---|---|
| Diesel engine (microgrids) | 0.58 x 25.7 | 2.26 x 478 | 0.17 % to 12.3 % |
| Gas engine (data centres) | 1.55 x 32.5 | 2.26 x 478 | 0.57 % to 12.3 % |

**The bad end is worse than today's 5 % and 3 %.** It is also worse than the roughly 5.5 % up to which the microgrid with both boards split still holds.

**Bad end: step 1 of the rule in `template-table.md`.** NERC publishes how much of the time an engine was out *when it was needed* (EFORd). That is the figure the reliability run needs. "Equivalent" means that hours at reduced output count as lost hours in part, so it reads slightly high; the brochures do not give the figure without them (FORd). The class covers all piston engines, diesel and gas (unit codes 400 to 499). The highest five-year figure in NERC's own tables is 12.31 % (2010 to 2014, 203 engines).

**Its hours: 478 h, the longest repair time in any survey** (IEEE 1980, standby engines). NERC gives no repair time. With 478 h, 12.31 % means 2.3 failures a year. The surveys that count per calendar year saw 0.1 to 4.9. With the 37 h of the US Army data it would take 29 failures a year, which nobody saw.

**Good end: failures and hours from one survey each.** Diesel: the Army survey's packaged engines in continuous use. Gas: the DOE survey's engines of 800 kW to 3 MW.

**A site with its own records should enter its own figure.** NERC's engines ran 7 to 21 % of the time in power plants; a well kept site engine can be much better. That is the way out of "not decided", and the note beside the range in the app has to say so: which record to enter (failures a year, mean repair time, failed starts per start), and where typical fleets lie: NERC's latest figure is 6.5 % (2021 to 2025).

## Decided by GK A2

1. **12.31 %, not 14.41 %.** ISO New England's copy of the NERC tables shows 14.41 % for 2007 to 2011. NERC no longer offers that edition, and the copy has a mistake: for 2011 to 2015 it shows 3.70 %, which is the figure for 2015 alone; NERC's own is 8.97 %. Nobody can check 14.41 % in the original.
2. **One bad end for both fuels.** Step 1 takes the largest, and NERC's class covers both. The one survey of gas engines alone gives less: the worst single engine of 800 kW to 3 MW was out 6.63 %.
3. **Rates per running hour of standby engines stay out**, see below.

## Sources

"Failed starts" says whether the source's rate includes them.

| Source | Engines | Counted | Figures | Failed starts |
|---|---|---|---|---|
| NERC, Generating Unit Statistical Brochures 3 and 4, five-year editions [1] | piston engines of power plants, all sizes; running 7 to 21 % of the time | 151 to 219 engines, 584 to 908 engine years | EFORd: 12.31 % (2010-14), 8.97 (2011-15), 5.83 (2012-16), 5.87, 6.23, 7.23, 7.92, 6.58, 6.12, 6.40, 6.32, 6.47 % (2021-25). Single years: 3.70 % (2015) to 11.28 % (2019) | **partly**: the hours out after a failed start are in, the missed start itself is not. Starts that worked: 98.2 to 99.6 % |
| US Army, TM 5-698-5, p. B-6 (PDF p. 26) [2] | diesel, packaged, 250 kW to 1.5 MW, continuous | 155 failures, 266 engine years | 0.583 a year x 25.7 h = 15 h/yr | not stated; no starts recorded |
| same | same, standby | 83 failures, 672 engine years | 0.124 x 18.3 h = 2.3 h/yr | same |
| same | diesel, unpackaged, 750 kW to 7 MW, continuous | 328 failures, 181 engine years | 1.816 x 25.1 h = 46 h/yr | same |
| same | same, standby | 149 failures, 235 engine years | 0.633 x 24.1 h = 15 h/yr | same |
| Army data again, waits for parts included: NREL/TP-7A40-83132, table A-2, p. 20 (PDF p. 28) [3] | diesel, packaged | as above | one failure in 31,497 h, 37.3 h | same |
| DOE/ORNL database 2004, table 4.3, p. 4-4 (PDF p. 34); tables 5.2 and 5.3, p. 5-2 (PDF p. 38) [4] | piston engines in combined heat and power, 100 to 800 kW | 8 engines, 75 forced outages | average 1.98 % out, worst engine 5.05 % | not stated; starts and failed starts were recorded |
| same | same, 800 kW to 3 MW | 18 engines, 60 forced outages | average 0.85 % out, worst engine 6.63 % | same |
| DOE data again, heat recovery left out: [3], table B-2, p. 22 (PDF p. 30) | gas engines, 100 to 800 kW | 25.3 engine years | one failure in 1,773 h, 20.0 h = 99 h/yr | not stated |
| same | gas engines, 800 kW to 3 MW | 36.2 engine years | one failure in 5,666 h, 32.5 h = 50 h/yr | not stated |
| Smith et al. 1990, in Bollen, p. 75 [5] | diesel and gas turbine sets, 600 to 1,800 kW | 708 unit years in 22 plants, all types | packaged diesel, continuous: 83 days (75 to 90) x 6.4 h = 28 h/yr, at most 31. Auxiliary diesel, continuous: 93 days x 2.9 h = 11 h/yr. Standby: 380 days x 3.9 h and 290 days x 2.8 h | **no**, given apart |
| IEEE 1980 (O'Donnell), in Bollen, p. 71 [5] | standby piston engines, industry and commercial buildings | not given in Bollen; the narrow interval (170 to 200 h) means far more than 10 | one failure in 185 **running** hours, 478 h repair | **no**, given apart: 1.3 % (0.8 to 1.9) |
| Marqusee and Jenket 2020, tables 2 and 3 (PDF pp. 10-11) [6] | standby diesels, three data sets | 239 US engines; nuclear plants; 147 Hong Kong engines | one failure in 1,662, 636 and 61 **running** hours | **no**, given apart: 0.13, 0.66 and 1.65 % |

## Three things kept apart (issue 30, point 8)

**1. Failures while running, and hours out:** the range above. Standby and continuous duty are separate rows in the table of sources. The range uses continuous duty for the good end; NERC's engines ran 7 to 21 % of the time, on demand.

**2. Failures to start, per demand (E4-40): 0.13 % to 1.88 %.** The good end is the well kept US engines, the bad end the upper limit of the Hong Kong interval (1.44 to 1.88 %, [6] table 3). Observed: 0.13 % (239 well kept US engines), 0.66 % (US nuclear plants), 0.94 % (well kept fleet of PowerSecure, [3] p. 19, PDF p. 27), 1.3 % (IEEE 1980), 1.65 % (147 poorly kept Hong Kong engines), 0.4 to 1.8 % (NERC, 86 to 219 engines). Bollen's table 33 (p. 76) also has 1 in 270, 1 in 58, 1 in 55 (twice), 1 in 33 and 1 in 11 starts. The last two stay out: how many starts stand behind them is not known. If E4-40 adds failed starts to NERC's 12.31 %, the hours out after a failed start are counted twice; the missed start itself is not.

**3. Several failing together.** US nuclear plants, two editions [7], [8]. The share of failure events that takes more than one engine of a group, mean with the 95 % limit in brackets:

| Group | Edition | Failure | Two engines | Three | Four |
|---|---|---|---|---|---|
| 3 engines | 2006 to 2020 | running | 1.10 % (2.43) | 0.35 % (1.13) | - |
| 3 engines | 2006 to 2020 | at start | 0.47 % (1.25) | 0.27 % (0.88) | - |
| 4 engines | 2006 to 2020 | running | 0.71 % (1.62) | 0.46 % (1.20) | 0.15 % (0.60) |
| 4 engines | 2006 to 2020 | at start | 0.38 % (0.98) | 0.23 % (0.70) | 0.12 % (0.47) |
| 3 engines | 1997 to 2010 | running | 0.81 % (2.10) | 0.42 % (1.37) | - |
| 3 engines | 1997 to 2010 | at start | 0.71 % (1.59) | 0.38 % (1.05) | - |
| 4 engines | 1997 to 2010 | running | 0.70 % (**1.72**) | 0.37 % (**1.12**) | 0.19 % (**0.73**) |
| 4 engines | 1997 to 2010 | at start | 0.60 % (**1.29**) | 0.33 % (**0.85**) | 0.16 % (**0.54**) |

- **Bad end (GK A2): the bold figures of the older edition**, because more shared events stand behind it: 4 running and 4 starting, against 3 and 1 in the newer one. Pages: 2006 to 2020, pp. 381 and 387 (PDF pp. 401 and 407); 1997 to 2010, pp. 329 and 333.
- **Not for the app's common-cause group.** That group takes every engine out at once, while about two thirds of these failures take only two of three. E4-40 builds it by group size.
- **These are shares of events, not of one engine's failures.** Counted per engine of a group of three, about 3.2 % of its failures while running are shared: (2 x 1.10 + 3 x 0.35) / (98.56 + 2 x 1.10 + 3 x 0.35), from the newer edition.
- **Few events stand behind it**, and nuclear plants look after their engines closely. A poorly kept site will not do better. No figure for ordinary standby engines was found.
- **No double counting:** the shared failures are part of the 12.31 %, not on top of it.
- The templates assume no shared failures between engines today.

## What was left out, and why

- **Rates per running hour of standby engines** (185 h, 61 h). They cannot be turned into a share of the year without knowing how long the engine runs. Applied to an engine that runs all year they would give a machine that is broken most of the time, which no survey of continuous engines saw. Whoever simulates a long outage on standby engines must look at them again: a poorly kept one then fails after 61 h on average.
- **Planned maintenance** is in none of the figures of the range. NERC's engines were out for it another 2 to 6 % of the time.
- **Which size the NERC engines have** is not published. Smaller engines report voluntarily.
- **The gas turbine and the combined cycle of the data centres** have their own table: `gas-turbines.md`.

## References

1. NERC, Generating Unit Statistical Brochures 3 (units reporting events) and 4 (all units reporting), row "Diesel", https://www.nerc.com/programs/reliability-assessment--performance-analysis/generating-availability-data-system/gads-conventional/generating-unit-statistical-brochures ; class and formula: GADS Data Reporting Instructions 2025, unit codes, and appendix F, formula 25. The copy: ISO New England, "NERC GADS EFORd Class Averages", 12 March 2026, https://www.iso-ne.com/static-assets/documents/genrtion_resrcs/gads/class_ave_2010.pdf
2. US Army, TM 5-698-5, Survey of Reliability and Availability Information for Power Distribution, Power Generation, and HVAC Components.
3. J. Marqusee, A. Stringer, "Distributed Energy Resource (DER) Reliability for Backup Electric Power Systems", NREL/TP-7A40-83132, 2023, https://www.osti.gov/biblio/1964053
4. Energy and Environmental Analysis for ORNL/DOE, "Distributed Generation Operational Reliability and Availability Database", 2004, https://www.energy.gov/sites/prod/files/2013/11/f4/dg_operational_final_report.pdf
5. M.H.J. Bollen, TU Eindhoven report 93-E-276, 1993. The surveys were read through this report, not in the original.
6. J. Marqusee, D. Jenket, "Reliability of Emergency and Standby Diesel Generators: Impact on Energy Resiliency Solutions", Applied Energy 268, 2020, accepted manuscript, https://www.osti.gov/biblio/1659849
7. Z. Ma, K. Kvarfordt, "CCF Parameter Estimations, 2020 Update", INL/EXT-21-62940, revision 1, 2022, https://nrcoe.inl.gov/publicdocs/CCF/ccfparamest2020rev1.pdf
8. US NRC, "CCF Parameter Estimations, 2010 Update", data 1997 to 2010, https://nrcoe.inl.gov/publicdocs/CCF/ccfparamest2010.pdf
