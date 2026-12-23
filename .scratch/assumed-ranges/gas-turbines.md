<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Gas turbine and combined cycle: sources and a range

Status: chosen by GK A2 on 23 December 2026, for the owner. No template result with these values has been looked at. No code uses them.

Today, without a source: 3 % and 24 h for the 20 MW gas turbine (simple cycle) and the 20 MW combined cycle that the user can switch on in both data centres. Both are off in the templates as shipped, so no shipped verdict depends on them.

## The range

| Machine | Good end, a year x hours | Bad end, a year x hours | Out of service, good to bad | NERC's latest, 2021 to 2025 |
|---|---|---|---|---|
| Gas turbine, 20 MW | 1.73 x 27.4 | 2.67 x 501.75 | 0.54 % to 15.3 % | 10.6 % |
| Combined cycle, 20 MW | 2.21 x 33 | 1.58 x 501.75 | 0.83 % to 9.07 % | 4.95 %, mostly far larger plants |

- **Bad end: step 1 of the rule in `template-table.md`**, the highest five-year figure in NERC's own tables of how much of the time a unit was out when it was needed (EFORd). Gas turbines of 20 to 49 MW: 15.28 % (2010 to 2014, 241 units). Combined cycle: 9.07 %, the worst of 21 turbines with heat recovery of 3 to 20 MW in the DOE survey, as the fuel cell takes the worst of its 15.
- **Its hours: 501.75 h for both**, the longest mean down time of one turbine in the DOE survey (3 to 20 MW). Planned stops are in it. NERC gives no repair time. With the next longest time, 111.6 h (Smith 1990), 15.28 % would take 12 failures a year; the surveys saw 0.2 to 5. The share decides; the hours only split it.
- **Good end: failures and hours from one survey each.** Gas turbine: US Army, packaged, continuous. Combined cycle: no survey of its own; DOE's turbines with heat recovery of 5 to 20 MW, the nearest in size and build.

## Decided by GK A2

**Combined cycle: 9.07 %, not NERC's 4.95 %.** A combined cycle is a gas turbine with heat recovery plus a steam turbine, so at the same size it cannot be out less than the turbine with heat recovery alone. NERC's 4.95 % (354 units, 2021 to 2025) is the figure for large plants.

## Failed starts

| Machine | Good end | Bad end | Source |
|---|---|---|---|
| Gas turbine | 0.48 % | 3.13 % | 1 in 210 (ARINC 1988, in Bollen, table 32, p. 76); NERC 20 to 49 MW, 2010 to 2014: 96.87 % of the starts worked. Between them: 1 in 155, 1 in 128, 1 in 125 |
| Combined cycle | 0.84 % | 1.34 % | NERC: 99.16 % (2021 to 2025, units reporting events) and 98.66 % (2012 to 2016) of the starts worked |

**The gas turbine figures come from units that mostly stand still:** NERC's ran 1.5 to 5 % of the time. NERC's combined cycle plants ran more than half of it.

NERC's share includes the hours out after a failed start, but not the missed start itself. No figure for several turbines failing together was looked for: the templates offer one unit of each.

## Sources

"Failed starts" says whether the source's rate includes them.

| Source | Machines | Counted | Figures | Failed starts |
|---|---|---|---|---|
| NERC, Generating Unit Statistical Brochure 3 (2010-14) and 4 (all later) [1] | gas turbines, 20 to 49 MW; running 1.5 to 5 % of the time | 241 units, 917 years (2010-14); 110 units, 479 years (2021-25) | EFORd 15.28 % (2010-14), 14.77 (2011-15), 12.97 (2012-16), 11.15 (2018-22), 10.59 % (2021-25) | partly |
| same | combined cycle, all sizes; running 53 to 60 % of the time | 179 to 354 units, 775 to 1,470 years | EFORd 4.78 % (2010-14), 4.44, 4.29, 4.11, 3.94, 3.81, 3.87, 4.06, 4.43, 4.71, 4.91, 4.95 % (2021-25) | partly |
| US Army, TM 5-698-5, p. B-7 (PDF p. 27) [2] | gas turbine, packaged, 750 kW to 7 MW, continuous | 290 failures, 168 years | 1.728 a year x 27.4 h = 47 h/yr | not stated |
| same | same, standby | 109 failures, 583 years | 0.187 x 6.2 h = 1.2 h/yr | same |
| DOE/ORNL database 2004, table 4.4, p. 4-4 (PDF p. 34); tables 5.6 and 5.7 (PDF pp. 40-41) [3] | gas turbines with heat recovery, 3 to 20 MW | 21 units, 206 forced outages | average 2.88 % out, worst 9.07 %; mean down time 68.6 h, longest 501.75 h, planned stops in it | not stated |
| same | same, 20 to 100 MW | 9 units, 33 forced outages | average 1.37 % out, worst 6.63 %; 75.3 h, longest 288.5 h | same |
| DOE data again: NREL/TP-7A40-83132, table B-3, p. 23 (PDF p. 31) [4] | gas turbines, 5 to 20 MW | 90.3 years | one failure in 3,955 h, 33 h = 73 h/yr | not stated |
| Smith et al. 1990, in Bollen, p. 75 [5] | gas turbines, 600 to 1,800 kW | 708 years in 22 plants, all types | continuous: 80 days (70 to 95) x 7.2 h; standby: 1,160 days x 111.6 h | no, given apart |

**Left out:** 6.22 % for combined cycle and other figures for the years before 2010. They stand only in ISO New England's copy of the NERC tables, which has mistakes (see `gensets.md`): for 2011 to 2015 its gas turbine figure, 12.13 %, is not NERC's 14.77 % either.

**The note beside the range** has to say where typical units lie (last column of the first table) and that a site with its own records should enter them: failures a year, mean repair time, failed starts per start.

## References

1. As reference 1 of `gensets.md`; rows "Gas turbine 20-49" and "Combined cycle".
2. US Army, TM 5-698-5, Survey of Reliability and Availability Information for Power Distribution, Power Generation, and HVAC Components.
3. Energy and Environmental Analysis for ORNL/DOE, "Distributed Generation Operational Reliability and Availability Database", 2004, https://www.energy.gov/sites/prod/files/2013/11/f4/dg_operational_final_report.pdf
4. J. Marqusee, A. Stringer, "Distributed Energy Resource (DER) Reliability for Backup Electric Power Systems", 2023, https://www.osti.gov/biblio/1964053
5. M.H.J. Bollen, TU Eindhoven report 93-E-276, 1993. The surveys were read through this report, not in the original.
