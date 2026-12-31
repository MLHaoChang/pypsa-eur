# Library review, group `failures` (31 December 2026)

Failure rates, repair times, failed starts, switching times, shared causes and maintenance of equipment and of the grid connection. Judged on master (38b2929943) and on pull request #3295 (`claude/assumed-range-values`, 24b65f150b). Rows: `failures.tsv`, 45.

h/yr = failures a year x hours each = hours a year the part is out. "Template figure" = hours without electricity a year, from the PR's own `.scratch/assumed-ranges/before-and-after.md` (20,000 draws); none was re-run here.

## The ten findings that matter most

1. **The transformer without a spare is 5 to 100 times worse than three counted sources for the same size or voltage.** Today 1/65 a year x 1,178.5 h = 18.1 h/yr (IEEE survey of 1979, quoted correctly from Bollen's report, table 3, p. 7; its interval of 35 to 400 years fits only 2 to 10 failures). It is the PR's *good* case. Counted elsewhere:
   - US Army TM 5-698-5 (2006), above 10 and up to 50 MVA: 13 failures in 979 unit years, 3.0 h/yr (items E38-213 and E38-223; 11 of the 13 were repaired in 6 h on average, so small failures are in it).
   - Kloeppel 1990, 110 kV/MV, in the same Bollen report, p. 5: one in 30 years x 120 h = 4.0 h/yr (range 0.2 to 12). The PR takes its 110 kV breaker from this source, but not its transformer.
   - German statistics 2004 to 2011, 110 kV: 0.00881 a year x 16.19 h = 0.14 h/yr (260 events; already in the PR's table, used only to argue about the bad end).
   - Effect: both data centres read 18.2 h/yr in the good case against a goal of 3, "missed" in both cases. At 3 to 4 h/yr the good case sits at the goal and the verdict becomes "not decided". The grid connection of seven templates falls from 18.4 to about 4.3 h/yr in the good case; the concentrator's first stage (9.6 h) and the hydrogen hub (2.0 h) fall with it.
   - The owner chose the IEEE value (OUTAGE-DATA-2 and -4). This is a case for a new card, not a silent change.
2. **A standby engine is judged by its failures per calendar year; failed starts and failures per running hour are not in the library.** NREL/TP-7A40-83132 (2023), table ES-1: packaged diesel, one failure in 1,100 running hours (800 to 2,400; poorly kept 50), and 0.94 % failed starts. A 24 h island run then fails with about 3 % per engine. The PR's good end (0.58 failures a calendar year) gives 0.16 %. The PR's bad end (12.3 % out) covers it; the good end does not. The data are already in the PR's `gensets.md` ("No code uses them", E4-40).
3. **Battery: three values for one thing.** The app's default 2 % x 24 h = 175 h/yr has no document. The library's own Danish catalogue file says 0.4 % forced in 2025, falling to 0.25 % in 2050 (35 to 22 h/yr), and is "display only". The PR's good end is 10 h/yr, from one event of five hours; the same report states 0.28 % unplanned for that half year, which is 24.5 h/yr. Proposed good end 25 to 35 h/yr. Bad end 1,008 h/yr holds (California's fleet, 11.5 %). All nine templates; most in the concentrator's first stage.
4. **The class defaults for thermal and hydro plants say "≈ NERC GADS 2019–2023" and do not match it.** Gas turbine 5 and 6 % against 9.4 to 16.6 %; coal 7 % against 8.5 to 12.8 %; hydro 2 % against 4.7 % (15.8 % below 30 MW); oil 8 % against 25 % (steam) or 6.4 % (engines). Combined cycle (4 % against 4.7 %) and nuclear fit. The repair hours (40 to 150 h) have no source at all. Read from ISO New England's copy of NERC's table, not NERC's own file. None of the ten templates uses them; an entered site with such a carrier does, and is 2 to 3 times too good. The PR's own note for the gas turbine says 10.6 %.
5. **The 3 MW diesels of the microgrids get the good end of engines up to 1.5 MW.** TM 5-698-5, p. B-6: 250 kW to 1.5 MW, continuous, 0.583 a year x 25.7 h = 15 h/yr (used); 750 kW to 7 MW, continuous, 1.816 x 25.1 h = 46 h/yr (the template's size). Small on the microgrids' result while the feeder decides.
6. **Grid connection on master: 0.2 % x 12 h, no source, in seven templates** (known, OUTAGE-DATA-3; the PR replaces it). Master also has typed pairs without a source: engines 3 % x 24 h and 5 % x 48 h, electrolyser 4 % x 48 h, fuel cell 3 % x 24 h in one template and 5 % x 36 h in another. The entered site's two critical feeders keep 0.5 % x 72 h = 43.8 h/yr in the PR too, 22 times the sourced hospital feeder (known, issue 04).
7. **Electrolyser: the PR's good end says "no source", but the library holds one.** Danish catalogue, PEM 100 MW: 4 % forced in 2025, 2 % from 2040, plus 12 to 7 planned days a year. Same number, so no result moves; it is the only failure figure with a published fall over the years, and nothing uses it.
8. **Fuel cell: the two ends are not "the best unit" and "the worst unit".** ORNL 2004, table 4.5, gives the lowest and highest of each column over 15 units below 200 kW; the PR pairs them. The report itself calls the long delays "not related to typical operation". Bad end 4,761 h/yr (54 % out). It counts only where the fuel cell is backup (data centre candidate).
9. **The line or cable to the grid is not counted anywhere.** The PR has chosen data (German 110 kV, checked here: overhead 0.00218 per km a year x 3.21 h; cable 0.0050 x 77 h) and no code. 5 km of cable add 2 to 4.7 h/yr, more than a goal of 3.
10. **Cooling and the MV breaker.** One chiller train is 1.0 a year x 24 h by judgement; TM 5-698-5 counts 0.118 x 12.6 h (239 failures), 16 times better (known in the PR). The MV breaker's 83 h is cited to an IEEE table nobody opened; Bollen gives the rate (one in 280 years) with 109 h, and shows 83 h only as a value another study used. 0.30 against 0.39 h/yr per breaker.

## How far hours without supply move between low and high, by kind

| Kind | Low, h/yr | High, h/yr | Template figure, good to bad case |
|---|---|---|---|
| Transformer above 10 MVA, no spare | 0.14 (proposed; today 18.1) | 93.7 | data centre 18.2 to 105 |
| Grid connection (breaker + transformer) | 0.4 (proposed; today 18.4) | 97.7 | concentrator stage 1: 9.6 to 53; hydrogen hub 2.0 to 13.4; ammonia 0.5 to 4.7 |
| Breaker alone (hybrid plant) | 0.3 | 4.0 | no demand, no figure |
| Public grid behind the connection | 0.0005 | 0.55 (storm year 61) | under 0.1 |
| Buried MV feeder, 1 km | 0.7 (median repair) to 1.95 | 5.83 | microgrid 1.95 to 13.9 (with the diesels) |
| 110 kV line or cable, per km | 0.007 | 0.94 | not counted |
| MV breaker / bus fault per breaker | 0.02 / 0.06 | 0.80 / 0.13 | about 0.3 per breaker |
| Diesel engine | 15 (46 for 3 MW) | 1,080 | in the microgrid figure above |
| Gas engine | 50 | 1,080 | data centre, small beside the transformer |
| Gas turbine / combined cycle | 47 / 73 | 1,340 / 793 | data centre candidates |
| Battery | 10 (proposed 25 to 35) | 1,008 | all nine |
| Solar inverter / wind turbine | 3 / 27 | 473 / 237 (263 at 97 %) | all nine / four |
| Fuel cell | 212 | 4,761 | only as backup |
| Electrolyser, hydrogen store, process machines | 350 / 104 / 13 | 2,920 / 2,117 / 2,255 | product lost, no electricity hours |
| Gas service line | 0.086 | 0.78 (Georgia 9.3) | data centre |
| Chiller train | 1.5 | 24 | 0.01 to 0.2 for 2 of 3 |

## What was checked, and how many

45 rows: 11 fine, 10 unmarked, 9 missing, 6 outdated, 6 wrong, 3 two values.

Opened and read at the passage (downloaded, searched by number):
- Bollen, TU Eindhoven report 93-E-276 (1993): tables 3, 14, 42, 46; pp. 5, 21, 38, 71, 121. Every number the library and the PR take from it holds (transformer, cable, termination, breakers, bus, standby engine).
- US Army TM 5-698-5 (2006), appendix B: diesel, gas turbine, chiller, breaker, transformer, transfer switch, UPS rows.
- CEER 7th Benchmarking Report (2022): table 2-18 and table A 17. Both medians recomputed: 3.945 min and 0.135.
- ISO New England's copy of NERC's EFORd class averages, 2002 to 2024.
- NREL/TP-7A40-83132 (2023): tables ES-1, A-2, B-2, B-3.
- ORNL/DOE reliability database (2004): tables 4.4 and 4.5.
- German statistics (FNN, 2013), 110 kV: transformer, line, cable.
- Faulstich and others (wind): both tables. Wallgrove reports 2 and 3, Lumen for the CPUC (2024), EGIG 11th report (0.13 per 1,000 km a year; the library says 0.14).
- The repository's two Danish catalogue files, for forced and planned outage.

Checked a second time at the source: findings 1 to 5 (TM items E38-213 and E38-223, Kloeppel p. 5, NREL table ES-1, Wallgrove 0.28 % and five hours, the catalogue file's five values, ISO New England's 2019-2023 column, TM items E18-121 and E18-211).

## What was not checked, and why

- NERC's own files: the State of Reliability figures behind the transformer's bad end (1.07 %, read off a chart by the PR) and the brochure behind 12.3 %. NERC's page gave no file to an automated reader; the ISO New England copy shows 12.30 % for diesel 2010-2014 and 15.24 % for gas turbines 20 to 49 MW.
- The surveys behind Bollen (IEEE 1972, 1979, 1980, Gold Book) and IEEE 493 or 3006.8 themselves: paid. CIGRE brochures 642 and 939: paid; the public summary of 939 gives 1,204 major failures in 425,000 transformer years at 100 kV and above, which is 0.28 % a year, a fifth of the 1/65 used. Worked out from the summary, not quoted as a rate.
- Solar (three sources), electrolyser bad end (Jemena), hydrogen store, ammonia loop and the four mining machines: not reopened. They move no hours without electricity, by the PR's own check.
- Shared failures of engines and transformers (nuclear plant data in the PR's notes), Norway, Victoria, the gas interruptions by country: read in the PR's notes only.
- No template was run. The effects in finding 1 are scaled from the PR's table, not measured.
- OREDA: subscription, as 02-SOURCES.md already says.

## What to add to the library

1. A typical case for the 110 kV transformer and the grid connection beside the pessimistic one (finding 1), with an owner card.
2. For standby engines: failed starts per start (0.13 to 1.9 %, typical 0.94 %) and failures per running hour (one in 1,100 h; 800 to 2,400; poorly kept 50).
3. Forced outage by year from the Danish catalogue for battery and electrolyser, and planned days a year for every kind (LG-13 is still open).
4. The line or cable to the grid, per km, from the PR's `110kv-lines.md`.
5. Class defaults corrected to NERC's 2019-2023 or later table, by size class, with a source for the repair hours or none shown.
6. Kinds without any row: automatic transfer switch (0.051 a year x 4.1 h, 55 failures), UPS, inverter, rectifier and static switch (2 to 4 failures each, weak), shared failure of chillers and of engines.
7. Not found in any public source in this pass: chargers and shore power converters (port, truck charging), heat pumps and boilers (industrial plant), switching times, MW-size fuel cells.
