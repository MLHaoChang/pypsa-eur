<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Observed failure rates and repair times: hydrogen store, ammonia tank, synthesis loop, electrolyser and fuel cell, battery

Every figure below was read in the document (PDF text, or the page image for charts). "Worked out" marks arithmetic done here. "Plant-year" = one plant for one calendar year. PDF p. = page of the file; pr. = printed page.

Types: OBS = observed in operation. LAB = test rig. BOUND = only a limit follows.

## (a) Pressurised hydrogen store with compressor

No published failures-and-hours pair for a store of tens of tonnes was found. All of these are refuelling stations with less than 1 t stored, small high-pressure compressors, and stop-start duty.

| Source | Page | Exact figure | Units, period | Failures a year | Hours per failure | Planned stops / spares wait | Type |
|---|---|---|---|---|---|---|---|
| SunLine Transit, AQIP Final Report, https://ww2.arb.ca.gov/sites/default/files/2022-07/SunLine%20AQIP%20Final%20Report%20FINAL_accessible.pdf | PDF 25, pr. 17; definition PDF 23, pr. 15 | "average downtime of 20% and 9%, respectively" (H2 station = compression, storage, dispensing; electrolyser) | 1 station, storage 323 kg at 200 bar + 425 kg at 450 bar; Dec 2019-Nov 2020 | not given | not given; 20 % = 1,752 h a year (worked out) | planned stops IN; includes a compressor packing fault, dispenser move, cooling upgrade, Covid delays | OBS |
| NREL, Saur et al., AMR 2020 in023, https://www.hydrogen.energy.gov/pdfs/review20/in023_saur_2020_o.pdf | slide 17 | compressor "Events/Month" per station 2 to 3 (2.8 to Q3 2019); 5.6 labour hours a month | about 35 US retail stations, 2014 Q3-2019 Q3 | 24 to 36 maintenance EVENTS (worked out); not all are failures | 2.0 labour hours per event (5.6/2.8, worked out) | planned work seems to be IN (slide does not say) | OBS, labour not outage |
| same | slide 16 (chart cdpRETAIL_infr_23) | "Compressor ~0.5-4.5 hr"; chart axis is "Repair Labor Time (Hours)": compressor mean about 4, median 2.5; storage mean about 5.3, median 3, 75th percentile 7.5 (read off chart) | same | - | LABOUR hours, not hours out of service | no waiting for spares | OBS, labour not outage |
| NREL, Kurtz et al. 2020, https://www.osti.gov/pages/servlets/purl/1603259 | PDF 13, pr. 14 | mean fills between failure "less than 500, which can be translated to approximately 15 days" | 29 US stations to 2017 | about 24 or more, WHOLE station, mostly dispensers (worked out: 365/15) | none | unscheduled only (69 % of 4,663 events, PDF 6) | OBS |
| NREL, Terlip et al., AMR 2015 tv019, https://www.hydrogen.energy.gov/pdfs/review15/tv019_terlip_2015_o.pdf | slide 7 | "Mean Time Between Failures 49 days"; 4 major failures; 753 operating hours | 1 diaphragm-type test compressor, one year | 7.4 calendar (worked out: 365/49); 46 per 8,760 running h (worked out: 4/753) | slide 10: under 1 h, 3 h, 4 h hands-on; parts lead time 3 and 6 weeks | spares wait apart | LAB (NREL site, deliberately cycled) |
| H2ME D5.38, https://h2me.eu/wp-content/uploads/2024/04/D5.38_ExecutiveSummary_HRS_under_high_utilisation_FV.pdf | slides 10 and 12 | availability "of 97.1%" without stations under 80 %, "90.7%" for all 26; compressor 32 % and hydrogen storage 10 % of downtime | 26 European stations, Q1 2023 (shares: project data to Q1 2023) | none | none. Compressor + storage share: 42 % of 9.3 % = 3.9 % out, about 340 h a year; 42 % of 2.9 % = 1.2 %, about 107 h (worked out; mixes a quarter with a project-long share) | planned maintenance NOT in; spares wait in | OBS |
| ATCO Refueller report, https://www.wa.gov.au/system/files/2024-03/atco-australia-hydrogen-refueller-capital-works.pdf | PDF 6, pr. 3; PDF 19 | availability "approximately 76%"; spares lead time "12 weeks to 36 weeks, in one case up to a year" | 1 station (about 65 kg stored), first 12 months | none | none; causes named include compressor seals | not stated; spares wait in | OBS |

Vessels alone: TM 5-698-5 (link below), PDF 31, pr. B-11: air receivers 0.00272 failures a year, 7.00 h, 734.4 unit-years. Air, not hydrogen; repair time without waiting. Electric air compressors, PDF 22, pr. B-2: 0.07601 a year, 9.27 h, 315.7 unit-years.

Leaks only, no outage: HyRAM 3.1 manual (SAND2021-5812, https://www.osti.gov/servlets/purl/1784842), Table 2-2, PDF 20: compressor median 5.8e-3 a year for a 1 %-area leak, 1.2e-5 for full bore; cylinder 5.4e-7 and 1.6e-7. A statistical estimate from generic and hydrogen data. Not usable as an outage rate.

WARNING: Lochhead et al. (Wind, 2024) quote NREL's 5 h (compressor) and 10 h (storage) as "mean time to repair". The NREL chart's axis is labour time. Do not carry those over as hours out of service.

## (b) Refrigerated ammonia tank, boil-off compressors, loading pumps

No observed outage rate for a whole tank system was found. By component class:

| Source | Page | Exact figure | Units, period | Failures a year | Hours per failure | Notes | Type |
|---|---|---|---|---|---|---|---|
| US Army TM 5-698-5 (2006), https://www.wbdg.org/FFC/ARMYCOE/COETM/tm_5_698_5.pdf : Compressor, Refrigerant, Screw Type (H11-100) | PDF 25, pr. B-5 | 12 failures, 217.5 unit-years | facilities in the US, 1990s collection | 0.05517 | 10.83 | calendar time; repair time EXCLUDES waiting for parts and crews; planned stops apart. Building chillers, not -33 C ammonia | OBS (15 % of the database is "soft" data that relies on staff memory, section 4-2) |
| same: Compressor, Refrigerant, all (H11-000) | same | 17 failures, 1,255.3 unit-years | same | 0.01354 | 8.68 | same | OBS |
| same: Pump, Centrifugal (H26-100) | PDF 29, pr. B-9 | 8 failures, 1,376.8 unit-years | same | 0.00581 | 6.75 | same | OBS |
| same: Tank, Liquid (E37-200) | PDF 31, pr. B-11 | 6 failures, 1,244.5 unit-years | same | 0.00482 | 21.83 | water, fuel and day tanks, not refrigerated | OBS |
| Goswami and Nand 2021 (link below), refrigeration compressor of ammonia plants | PDF 4, pr. 195 | "Refrigeration compressor downtime was 18.9 days for the period faced by 3 plants"; one plant 14.8 days | 29 plants, 3 years = 87 plant-years | at least 0.034 (3 plants / 87, worked out; number of events not given) | at most 151 on average (18.9 d / 3); one event 355 h (14.8 d) | real ammonia refrigeration compressor, but a large turbine-driven centrifugal machine of the loop, not a boil-off set. Mechanical causes only. Whole outage, so spares wait in | OBS |
| Fertilizers Europe, Guidance for inspection of refrigerated ammonia tanks, https://www.fertilizerseurope.com/wp-content/uploads/2019/08/Guidance_for_inspection_of_atmospheric__refrigerated_ammonia_storage_tanksVJ_website.pdf | section 3.6, Table 1, PDF 18-20 | "18 incidents were found" | AIChE symposium papers, no number of tank-years | none | none | cannot give a rate | OBS, no denominator |

Low end by adding one running screw compressor, one pump and the tank in series (worked out): 0.0552 + 0.0058 + 0.0048 = 0.066 a year, about 11 h. No observed BAD rate found.

## (c) Ammonia synthesis loop

Goswami and Nand, "Analysis of Production Loss in Ammonia and Urea Plants during 2017-2020", Indian Journal of Fertilisers 17 (3), 192-201, March 2021, https://fertiliser-society.org/wp-content/uploads/2023/03/Analysis-of-Production-Loss-in-Ammonia-and-Urea-Plants-IJF-March-21.pdf

Table 4, PDF 3, pr. 194: days of mechanical downtime, all plants together over three years (checked on the page image). The hours a year are worked out: (loop + syngas compressor) / plants / 3 x 24.

| Period | Plants | "Synloop & Refrigeration", days | "Syngas Compressor", days | Both, h per plant-year | Out |
|---|---|---|---|---|---|
| 2008-11 | 26 | 78.0 | 76.4 | 47.5 | 0.54 % |
| 2011-14 | 27 | 157.6 | 96.0 | 75.1 | 0.86 % |
| 2014-17 | 27 | 108.3 | 37.6 | 43.2 | 0.49 % |
| 2017-20 | 29 | 147.4 | 53.2 | 55.3 | 0.63 % |

- The table gives days, NOT the number of failures, by section. Whole plant, Table 2 (PDF 2, pr. 193): 2.69 plant-related shutdowns per plant-year.
- Rate for the loop, an ASSUMPTION: if a loop stop lasts as long as the average plant-related stop (53.5 h), 43 to 75 h a year is 0.8 to 1.4 failures a year. The product (hours a year) is observed; the split is not.
- Floor: "Eleven plants faced downtime due to problems in synthesis gas compressor" (PDF 4, pr. 195): at least 11 in 87 plant-years, 0.13 a year.
- Single stops, same page: converter outlet nozzle leak 20.3 days (487 h, "in one plant", may be more than one stop); syngas compressor vibration 12.5 days (300 h); high axial displacement 5.6 days (134 h); intercooler tube leak 4.5 days (108 h); three stops 2.5 days together (20 h each); others "less than a day".
- Covers mechanical causes only; electrical, instrument and process causes (Table 3: 0.3, 0.3, 0.06 days per plant-year for the whole plant) are not split by section. Planned turnaround apart (14.5 days). Real outages, so spares wait is in.
- Inner inconsistency: Table 3 gives 5.3 days mechanical for 2017-20, the text says 4.3, and Table 4 works out to 4.9 (428.1/87).
- Plants are over 20 years old, base load. A loop on varying electrolysis hydrogen cycles more: not covered.
- ICI/Davy paper for UNIDO, 1975 (https://downloads.unido.org/ot/46/89/4689816/00001-10000_06801.pdf), PDF 6: "the loop is only a minor contributor to downtime". No number.

Abstract / search text only, NOT read: FAI paper "Safety and Reliability in Operation of Indian Ammonia and Urea Plants" (scribd 650017533, page would not load): syngas compressor 68.0 days (2002-05) and 158.7 days (2005-08), loop and refrigeration 21.2 and 116.7 days, 24 and 23 plants. US survey 1969-71 (Minerals Yearbook): nine shutdowns a year and 49 days out, whole plant.

## (d) Electrolysers and stationary fuel cells

| Source | Page | Exact figure | Units, period | Failures a year | Hours per failure | Planned / spares | Type |
|---|---|---|---|---|---|---|---|
| Electrolyser: SunLine (link above) | PDF 25, pr. 17 | electrolyser "9%" average downtime | 1 PEM unit, 900 kg a day, Dec 2019-Nov 2020 | not given | not given; 788 h a year (worked out) | planned IN | OBS |
| same | PDF 26, pr. 18 | heater failure "and delayed shipping of replacement parts, caused the electrolyzer to shut down for 6 days" | one event, June 2020 | - | 144 | spares wait IN | OBS |
| Electrolyser: Jemena Western Sydney Green Hydrogen Hub, technical report, https://arena.gov.au/assets/2024/01/Jemena-Power-to-Gas-Demonstration-Project-technical-report.pdf | PDF 4 (summary), 16 (pr. 15-16), 18 | "out of operation for four months in total in 2022"; diode spares "prevented the operation of the facility for two months" | 1 PEM package, 500 kW, test year 2022 | not given | about 1,460 for the diode failure (two months, worked out) | spares wait IN; other causes: sensors, buffer-store leaks | OBS, first year of a pilot |
| Fuel cell: EEA for ORNL/DOE, DG Operational Reliability and Availability Database, https://www.energy.gov/sites/prod/files/2013/11/f4/dg_operational_final_report.pdf | Table 4.5, PDF 35, pr. 4-5 (also ES.3, PDF 10) | mean time between forced outages min 1,416.71, average 2,004.47, max 2,696.33 h; mean down time min 66.92, average 369.24, max 1,686.83 h; forced outage rate 4.31 / 22.94 / 57.51 % | 15 units up to 200 kW, 2000-2002 | 3.2 best, 4.4 average, 6.2 worst, per 8,760 SERVICE hours (worked out) | 67 best unit, 369 average, 1,687 worst unit | planned apart; includes long waits for service and parts, which the authors say distort it | OBS |
| same | Table 5.4, PDF 39, pr. 5-3 | forced outage: 109 events, 56,383.8 h | same | 3.6 per calendar year (109 / 30 unit-years, worked out, IF two years each) | 517 (worked out) | same | OBS |
| Fuel cell: PNNL report on fuel cells for the US Army Forces Command (data to 1998), https://www.osti.gov/servlets/purl/4717 | PDF 38 | first DoD set "a little over 900 hours" between forced outages | 12 units of 200 kW | 9.7 per 8,760 h (worked out) | none; raw availability "51 to 83" % | - | OBS |
| same | PDF 18, pr. 7 | "2000 hours", "over 140 units" | maker's fleet since 1992 | 4.4 | none; availability "estimated to be 95 %" | - | probably supplier-reported |
| Fuel cell: ORNL, 200 kW PC25C, https://info.ornl.gov/sites/publications/Files/Pub57462.pdf | Table 1, PDF 13, pr. 6 | MTBF 288 h, mean down time 93 h, availability 75.6 % | 1 unit, June 2003-June 2004 | 23 in the year (2,134/93, worked out) | 93 | mostly relay trips with manual reset by the utility, so not machine failures | OBS, not representative |
| Backup fuel cell: NREL/TP-5400-60730, https://www.osti.gov/servlets/purl/1260144 | PDF 20-21, pr. 8-9 | 2,583 of 2,596 operations uninterrupted (99.5 %); of the 13, 8 were system failures (PDF 21); 94 % of systems had none | 136 units, mostly 4-6 kW, reported in detail (PDF 20, 22), August 2009-December 2013 | start failure 0.5 % per demand | none | standby duty | OBS |

Not observed, do not use for the BAD end: Lochhead 2024 (electrolyser repair time borrowed from NREL compressor labour hours); OSTI 17367899 (assumed rates).
Refused or not read: Jupiter 1000 paper (Brissaud, Energies 18 (23) 6184, and its preprint: 403). Search text only: "nearly fifty failures" in over 5 years on the whole plant, less than 30 % of them in hydrogen production; so at most about 3 a year. ERDC/CERL TR-06-19 (DoD fuel cell fleet, forced outage tables): dtic.mil refused.

## (e) Grid or site batteries

| Source | Page | Exact figure | Units, period | Failures a year | Hours per failure | Planned / spares | Type |
|---|---|---|---|---|---|---|---|
| Lake Bonney, 25 MW / 52 MWh, https://arena.gov.au/assets/2023/08/LBBESS-Final-KS-Report_Public1.pdf | PDF 15-16, pr. 15-16 | "No unplanned outages have occurred during this period"; worst month 96.90 % | 1 site, first 2 years | 0 in 2 years (BOUND) | none | planned listed apart; partial faults were fixed in planned work | OBS, owner's report |
| Wallgrove, 50 MW / 75 MWh, report 2, https://arena.gov.au/assets/2023/10/Transgrid-Wallgrid-grid-batterty-Operations-report-2.pdf | PDF 26, pr. 26 | unplanned 0.28 %, one event, "approximately five hours" | 1 site, July-Dec 2022 | 2 annualised | 5 (text) or 12 (0.28 % of 4,416 h, worked out) | planned 1.5 % apart | OBS |
| Wallgrove, report 3, https://arena.gov.au/assets/2024/02/TransGrid-Wallgrove-Battery-Operations-report-3.pdf | PDF 30, pr. 30 | "Unavailable due to unplanned outages 3.66%"; Table 10 lists four outages (two battery repairs, main transformer trip, cable sealing) | same, Jan-June 2023 | 8 annualised (4 in 181 days) | 40 (3.66 % of 4,344 h / 4, worked out) | planned 2.57 % apart; spares wait in | OBS |
| Both halves together | - | 5 outages, 171 h | 12 months | 5 | 34 (worked out) | - | OBS |
| Kyeremeh et al., IEEE Access 14 (2026), 1 MW / 2 MWh, https://sparklab.engr.uky.edu/sites/spark/files/2026-07/UK%20SPARK%20PPL%20Utility%20Scale%20BESS%20Field%20Experience%20Technology%20Review%20IEEE%20Access%202026.pdf | Table 2, PDF 4, pr. 74277; text PDF 7, pr. 74280 | unplanned outage 11.1, 12.1, 10.3, 33.8, 12.8, 7.2, 1.0, 2.1 % for 2018-2025 | 1 research unit, 8 years; mean 11.3 % (worked out) | not given | power converter failure "100 days" (2,400 h); driver boards "30-day" (720 h) | planned apart; spares wait in | OBS, research site |
| Lumen for the CPUC, 2024, https://www.cpuc.ca.gov/-/media/cpuc-website/divisions/energy-division/documents/energy-storage/2024-05-01_lumen_scaling-up-and-crossing-bounds-reportfinal.pdf | PDF 36, pr. 28 | forced outages "an average of 11.5% over the two-year period"; about 14 % in 2022, 10 % in 2023; plant trouble 75 % of events | whole CAISO fleet, 2022-2023, GW scale | none | none | "forced" = reported under 7 days ahead, so includes some maintenance and testing; includes partial derates and part of the Moss Landing aftermath | OBS, best fleet check |
| PNNL, Glacier 2 MW / 4.4 MWh, https://www.sandia.gov/ess-ssl/wp-content/uploads/2019/07/PNNL-PSE-Test-Report-Formatted_Final-PDF.pdf | PDF 12, pr. x | availability 64 %; 199 of 551 days lost, 48 plant-side, 30 battery management | 1 unit, test campaign | none | none | planned IN; PNNL-29378 (PDF 43) gives 75 % for the same unit, a different basis | OBS, test phase |

EPRI 3002034920 (2026) counts fires and similar incidents, not outages: not usable. NERC GADS batteries: no published table found. Dalrymple (ESCRI) report 2, PDF 14: availability 98.01 % and 97.35 %, no failures-and-hours split; the owner's guarantee is 96 %.

## Not reached
nrel.gov and docs.nrel.gov (proxy could not connect); mdpi.com, preprints.org, dtic.mil, pnnl.gov, energy.vic.gov.au (Ballarat, Gannawarra) refused (403); CUTE final report and JRC reports (EU sites showed a "temporary unavailability" page); old.faidelhi.org "Causes for loss time" (server error, twice; worth another try: https://old.faidelhi.org/Maintenance%20Practices%20and%20Case%20Studies/Causes%20for%20loss%20time-amm-urea.pdf); OREDA and IEEE 493 are paid books and were not opened. Bialek and Bielawski 2018 (21 refinery hydrogen compressors, 20 years) was read: shares of failures only, no rate, no hours.
