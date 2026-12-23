<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Bad end for the other assumed lines (integrated design, issue 30, point 7)

Status: chosen by GK A2 on 23 December 2026. No template result with these values has been looked at. No code uses them.

The surveys were read through Bollen's report [1], not in the original. The 1980 table behind today's 0.0036 x 83 h was not read.

h/yr = hours out per year in the long run, from failures a year and hours per failure. "Today" is the one value in `bop.py`.

| Line | Today | Bad end | Why (step of the rule below) |
|---|---|---|---|
| Breaker that alone feeds a load | 0.0036 x 83 h = 0.30 | 1/210 x 168 h = **0.80** | step 1: 0.80 (1972 survey), 0.35 (US Army), 0.04 (Egypt) |
| Cooling, 2 of 3 chillers needed | 1.0 x 24 h each = 0.20 | stays **0.20** | step 4: every source of step 1 is better than today's value |
| Protection that trips without a fault | 0.05 x 2 h = 0.10 | 1/15 x 4 h = **0.27** | step 2: Hong Kong gives a rate without hours; the 4 h are the longest seen |
| Breaker or protection that fails to clear a fault | 1 % per fault, 4 h | **6 %** per fault, **4 h** | step 2; the 4 h stand in for restoring a board after a wrong protection action, and "reached" names them as an assumption |

**Feeder cable, buried, 11 to 33 kV** (issue 37; chosen by GK A2 on 23 December 2026)

| Line | Normal, a year x hours | Bad end, a year x hours | h/yr, normal to bad |
|---|---|---|---|
| MV feeder cable, per km | 1/49.4 x 95.5 | 1/33.4 x 168 | 1.93 to **5.03** |
| MV cable termination, each (two per cable) | 1/3300 x 25 | 1/1130 x 451 | 0.008 to **0.40** |

For one cable of 1 km with both terminations: 1.95 h/yr normal, 5.8 at the bad end. **The length is the user's.** At the bad end one feeder alone is above 3 h/yr from about 0.45 km on, so a second feeder is what helps.

"Reached" also says, for every design with the cooling line: "A fault that stops all chillers at once is not counted; no published figure was found." The same goes for any other line that takes several machines as independent.

A breaker that opens without a fault is never added again per load breaker (see below).

## The rule for the bad end (GK A2, final, 23 December 2026)

One rule for every assumed line, machines and electrical parts. It replaces "highest rate with the longest repair, any source". Only machines in operation count; a test bench and staff estimates do not.

1. Sources with at least 10 counted failures or at least 10 machines that give a rate and hours, or the share of hours out over a year or more. Per source: its highest rate x its longest hours, or its share. The largest counts.
2. If there is none, but such a source gives a rate without hours: its highest rate x the longest hours any source observed.
3. If there is none of these either: the largest share or pair that any single source saw over at least a year.
4. Never better than today's value.
5. Nothing observed: no bad end, "not decided".

## Breaker that alone feeds a load

| Source | Machine, population | Failures a year | Hours | h/yr | Observed? |
|---|---|---|---|---|---|
| IEEE survey 1972, in Bollen [1], Table 14, p. 23 | metal-clad drawout, above 600 V; 68 plants for all equipment | 1/280, range 1/430 to 1/210 | actual downtime 109 (industry), 168 (plant) | 0.39; worst of its own range 0.80 | yes |
| US Army TM 5-698-5 [2], item E12-721, p. B-5 | vacuum, below 15 kV, above 600 A, normally closed; 10 failures in 425.1 unit years | 0.02352 | 14.80 | 0.35 | yes |
| Egypt 1980-1984, in [1], pp. 27-28 | 11 kV, all types, most of the survey's breakers outdoors | 1/49, range 1/70 to 1/37 | 2.1 | 0.04 | yes |

- The first row is the machine the library means. Its rate and its hours come from one survey.
- 168 h is without a spare breaker. With one, the same table estimates 5.2 h.
- **Does the row count breakers that open without a fault? Yes.** The 1972 survey lists "mal-trip" as 44 % of breaker failures ([1], p. 23). For metal-clad drawout breakers below 15 kV the Gold Book has 49 % "opened when it should not" (as quoted in National Gas [3], Table 2, p. 14). So such an opening must not be added once more per load breaker.
- The 1980 table behind today's 0.0036 and 83 h was not read itself.

## Cooling

| Source | Machine, population | Failures a year | Hours |
|---|---|---|---|
| [2] H10-000, p. B-4 | all chillers; 239 failures in 2,021.9 unit years | 0.118 | 12.62 |
| [2] H10-331, p. B-4 | open reciprocating, 50-200 t; 51 in 268.0 | 0.190 | 10.35 |
| [2] H10-520, p. B-4 | screw, above 300 t; **one failure** in 22.4 | 0.045 | 96 |
| [2] H14-000, p. B-5 | cooling tower; 27 in 839.1 | 0.032 | 80.89 |
| INL [4], Table 155, p. A-100 | chillers in US nuclear plants that normally run; 179 failures in 7,250,769 h | 0.22 | not given |
| INL [4], Table 155, p. A-100 | the same, standby chillers while running; 34 in 233,781 h | 1.27 | not given |

- The assumed 1.0 x 24 h per chiller (24 h/yr) is already worse than every pair the Army manual reports, also with its highest rate and longest repair (18 h/yr).
- The nuclear standby figure is higher in rate, but it is per running hour of machines that seldom run.
- **Gap that matters more than the ends:** the line takes the three chillers as independent. One fault that stops all of them (controls, shared pipe, water) is not in it, and no published share for chillers was found: the INL report on common faults does not name chillers. Example: 2 % of 1.0 failures a year stopping all three for 24 h adds 0.48 h/yr. The 2 % is only for the example.

## Protection that trips without a fault

| Source | What | Failures a year | Hours |
|---|---|---|---|
| Chan 1988, in [1], 4.2.8, p. 51 | Hong Kong grid 1981-1987, breaker operations without a fault per installed breaker; best year 1985, worst 1982 | 1/42 to 1/15 | not given |
| Fransen 1989, in [1], 4.3.7, p. 55 | supply of a large chemical plant, 7 1/2 years of data; wrong action of a relay or an operator | 1/140 | 4 |
| Mohan Rao and Sekhar 1990, in [1], 4.3.8, p. 55 | value used in a study | 1/1700 | 5 |
| IEEE survey 1972, in [1], 4.2.3, p. 49 | drawout breaker, mal-trip | 1/750 | in the breaker row |

- Hong Kong is a transmission and sub-transmission grid, so it is a stand-in for a site's own board. It is the worst year of the only observed series.
- The 4 h is what Fransen's study used. 5 h is from a study without own observations, so it is not proposed.

## Breaker or protection that fails to clear a fault

- Hong Kong 1981-1987: 95.1 % of system faults cleared correctly, range 94 to 96 % ([1], p. 51). So up to 6 % were not. That includes faults cleared by the wrong breaker, so it is on the high side.
- Studies in [1] use 0.1 to 6 %.

## Feeder cable

**Joints and terminations are not in the cable's rate.** The surveys used here count cable, joints and terminations apart. Terminations get their own row, because on a feeder of 0 to 2 km they do not shrink with the length. **Joints are left out:** 0.03 h/yr each (1/1150 x 36.1 h, p. 95), at most 0.05 in any survey, and short feeders have few. That holds up to 2 km; for a longer feeder add 0.05 h/yr for each 500 m.

**Step 1, sources with a rate and hours, per km of buried cable:**

| Source | Voltage | Highest rate x longest hours | h/yr per km |
|---|---|---|---|
| AIEE 1959, 58 industrial plants ([1], p. 96) | not stated | 1/8 (non-leaded, in conduit) x 111 h (leaded, in conduit) | 13.9 |
| IEEE 1972 and Gold Book 1991 ([1], tables 42 and 44, pp. 94 and 98) | 600 V to 15 kV | 1/33.4 (paper, leaded) x 168 h (thermosetting) | **5.0** |
| US Army ([2], items E6-221 and E6-223) | 601 V to 15 kV | 0.066 (454 failures) x 15.7 h (46 failures) | 1.0 |
| Bovy 1991, 4,000 km in the Netherlands, 6 years ([1], p. 107) | 10 kV | 1/77 x 12.4 h | 0.2 |

**Rates without hours, for comparison:** 11 kV 1/19 to 1/23, 33 kV 1/58 (UK, 130,000 km years, p. 96); 20 kV 1/47 (Germany, p. 106); 10 to 12.5 kV 1/59 with joints (Netherlands, p. 103); 1/44 (rural USA, 9,000 failures, p. 104). The worst single cable types: 1/16 (20 kV LDPE) and 1/7.3 (30 kV PVC) (p. 104).

**Terminations:** the bad end takes the 1972 survey's rate for all terminations of 600 V to 15 kV and its longest hours, those of the thermosetting ones (table 46, p. 99). Long single repairs stretch that average (median 11 h), but they happened; its interval fits 10 to 14 failures. AIEE 1959 gives less, 1/310 x 17 h = 0.05.

**Rows not used, because fewer than 10 failures may stand behind them.** The survey does not give the count; its confidence interval fits about this many:
- AIEE, non-leaded cable buried directly, 1/6 x 190 h = 31.7 h/yr: 8 to 11 failures.
- IEEE 1972, thermoplastic terminations, one in 240 years: 7 to 13 failures.

**5.0, not 13.9 h/yr per km (GK A2).** 13.9 is the larger product, but the 1959 survey does not say which voltage its cables had, so it is not shown to be the same machine.

**Weak point:** no survey with hours covers 15 to 33 kV except one Gold Book row (1/90.7 x 16 h, above 15 kV). A second cable shortens none of these times, but it takes over while the first is repaired.

## Sources

1. M.H.J. Bollen, "Literature search for reliability data of components in electric distribution networks", EUT Report 93-E-276, TU Eindhoven, 1993, https://pure.tue.nl/ws/files/4315803/9312415.pdf. The surveys themselves were not read.
2. US Army, TM 5-698-5, "Survey of reliability and availability information for power distribution, power generation, and HVAC components", 2006, appendix B, https://www.wbdg.org/FFC/ARMYCOE/COETM/tm_5_698_5.pdf
3. National Gas Transmission, "St Fergus HV Switchgear", engineering justification paper, June 2023, https://www.nationalgas.com/sites/default/files/documents/St%20Fergus%20-%20HV%20Switchgear%20EJP.pdf
4. Idaho National Laboratory, INL/EXT-21-65055, "Industry-average performance for components and initiating events", 2020 update, November 2021, https://nrcoe.inl.gov/publicdocs/AvgPerf/AvgPara2020.pdf
