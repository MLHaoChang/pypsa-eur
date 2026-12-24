<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Observed failure rates and repair times, copper-concentrator machines

Every figure below was read in the document's own text or on its page image, unless the row says "secondary". "Worked out" means computed here from the document's counts and hours. Rates are per calendar year unless stated. Nothing here is a consensus value: most sources are student theses using one plant's maintenance log.

Status words: OBS = observed in operation; EST = staff estimate; TARGET; MODEL = model input; SUPPLIER.

**Read first: the definition problem.** Logs that count every trip give many short stops (0.6 h). Logs that count breakdowns give fewer, longer ones. Never pair a rate from one kind of log with a repair time from the other. Keep each rate x hours pair together.

## 1. Primary crusher

| # | Source, place in document | Machine, number, period | Failures/yr | Hours each | Planned stops / spare waits | Status and weakness |
|---|---|---|---|---|---|---|
| 1a | Escalante 2016, UCSM thesis, Annex, PDF pp123-126 (printed 109-112); machine Table 5, PDF p57 | One 60x113 in gyratory, 746 kW, 7,300 t/h, Peruvian copper mine, 2012-2014 | 195 (586 stops / 3 yr) | 0.58 (338.43 h / 586) | Planned apart; waits not stated | OBS. Counts include instrument trips. Worked out |
| 1b | same | same, only causes averaging 1 h or more | 9.7 (29 / 3) | 7.9 (228.32 / 29) | as above | OBS data, but the 1 h cut is ours, not the author's |
| 1c | same | eccentric fracture; mantle liner fall | 3 events each in 3 yr | 40.3; 15.6 | as above | OBS. Body text p65 says 15 liner falls, annex and figure say 3 |
| 1d | Barabady 2005, Lulea licentiate 2005:92, appended RAM 2005 paper, Table 4, PDF p75 (paper p114) | Primary crusher subsystem, Jajarm bauxite, plant 1 (newer), 8 months | 40.5 (27 in 8 months x 12/8) | 4.2 (114.27 / 27) | Not stated | OBS. Bauxite. Worked out and scaled from 8 months |
| 1e | same | same, plant 2 (older) | 91.5 (61 in 8 months) | 3.1 (190.25 / 61) | Not stated | as 1d |
| 1f | same thesis, second paper, Table 6, PDF p89 (printed 74); period PDF p86 (printed 71) | Primary crusher, one Jajarm plant, 1 year | 43 (count over the year) | 2.55 (109.45 / 43) | Not stated | OBS. Its availability 0.947 implies only about 2,065 h of exposure, so the plant seems to run part time: at continuous running the rate could be about 4x higher |
| 1g | Gamboa 2018, UPN thesis, Table 13, PDF p59 (printed 49) | "Crusher 1", unnamed Peruvian concentrator, 2014/15/16 | 11.9 / 13.5 / 12.0 (8,760 / MTBF 738, 650, 733 h) | not given | Not stated | OBS. No repair time; size missing; calendar or running hours not stated |
| 1h | Callo 2026, UCSM thesis, Table 5, PDF p72 (printed 51) | Two 60x113 gyratories, Peru, Sep 2023-Jun 2024 | not usable | 48, 54, 59, 113 (mean 68.5 of the four) | Not stated | OBS. Concave fractures only. Thesis KPIs contradict each other |
| 1i | IJISRT 26SEP1403, p2668 (PDF p2), already on file | One crusher, DR Congo, one year | 11 | 205 | All stops counted | OBS. One bad year; extreme BAD end |

## 2. Grinding mills

| # | Source, place | Machine, number, period | Failures/yr per mill | Hours each | Planned / waits | Status and weakness |
|---|---|---|---|---|---|---|
| 2a | Salazar 2024, UNI Lima, Table 7, PDF p65 (printed 52); size PDF pp51-52 | Two SAG mills 36 x 26.5 ft, Constancia copper mine, Peru, 2022 | 14 (28 / 2 mills) | 3.5 (98.7 / 28) | Corrective only; waits not stated | OBS. Worked out. Causes include electrical |
| 2b | same, Table 8, PDF p69 (printed 56) | same, 2023 | 28.5 (57 / 2) | 2.4 (138.3 / 57) | same | OBS. Worked out |
| 2c | same | 2022+2023, 4 mill-years | 21 (85 / 4) | 2.8 (237 / 85) | same | OBS. 0.68 % of the year |
| 2d | same, Table 7 row 1 | ML003 outer grate wear, 2022 | 2 events | 22.6 each (45.2 h) | same | OBS. Longest mode. Do NOT use 2024 (Table 9): cumulative column shows a missing row |
| 2e | Aballay & Lillo 2020, U. Atacama, Table 3.8, PDF p66 (printed 56) | One ball mill, Copiapo custom plant | 12.0 (60 / 5 yr) | 23.9 (1,433 / 60); pinion 324, trunnion bearing 168 | No preventive programme, so wear changes are counted as failures | Count OBS, hours EST ("aproximaciones en base a la experiencia", PDF p60). Period also given as 2013-2019, which gives about 8.7/yr |
| 2f | Gamboa 2018, Table 13, PDF p59 (printed 49) | Mills 1, 2, 4, unnamed concentrator, 2014-2016 | 12.0 to 18.1 (MTBF 732 down to 485 h) | not given | Not stated | OBS. No repair time |
| 2g | Becerra 2012 quoted in Gamboa Tables 2-3, PDF pp20-21 (printed 10-11) | Mill 7 x 10 ft, Casapalca Berna II, 2010 | 2.5 (MTBF 3,533.28 h) | 7.17 | Not stated | OBS but SECONDARY; original is access-restricted. Very small mill, one year, about 2 events |
| 2h | Siemens Antapaccay paper, Tables 1-3, PDF p9 | SAG and ball-mill DRIVES, 9,480 h | no count | total 0.0 / 2.1 / 0.2 h | corrective only | SUPPLIER; drives only, ramp-up. GOOD end cross-check only |

## 3. Flotation

| # | Source, place | Machine, number, period | Failures/yr | Hours each | Planned / waits | Status and weakness |
|---|---|---|---|---|---|---|
| 3a | Aguirre 2023, USM thesis, Annex "Tablas Jack Knife", PDF p57; cells PDF p14 | Rougher/scavenger cells, Caserones copper concentrator, Chile: 23 cells in 3 lines | 25 failures in all. Period NOT stated | 11.8 (295 / 25). Rotor 48, tank shell 12, transfer box 12, motor 20, launder 6, reducer 5, valve 2 | Failure stops; waits not stated | Presented as plant record, but round hours look like staff estimates. A one-year period is OUR inference: 4 box failures and MTBF 2,190 h (PDF p46) give 8,760 h. It is not stated which cells the counts cover |
| 3b | same, Table 2-5, PDF p33 | One transfer box | MTBF 584 h here, 2,190 h on PDF p46 | 12 | - | Internally inconsistent. Do not use the 584 h. A leak stops the whole line (PDF p22-23) |
| 3c | Becerra 2012 quoted in Gamboa Tables 2-3, PDF pp20-21 | Two OK-50 bulk cells, Casapalca, 2010 | 5.8 and 5.4 per cell (MTBF 1,507.44 / 1,627.824 h) | 6.33 and 6.83 | Not stated | OBS but SECONDARY. The two critical cells, one year, about 5 events each |
| 3d | Coelho et al. 2023, BJPE 9(4), PDF pp13-15 (printed 237-239) | COMPARABLE CLASS: four wet magnetic separators, iron-ore concentrator, 2 years | 13 to 19.5 per machine (26-39 / 2) | 7.14 to 14.87; longest 137.77 | Preventive apart (every 360 h); waits not stated | OBS. Comparable because it is a motor-driven wet separation machine in the concentrating stage; not a flotation cell |
| 3e | Moly-plant RAM study 2025, USM, Table 8-3, PDF pp22-23 (printed 21-22) | SFR flotation banks | 1.1 (MTBF 8,000 h) | 1 | - | MODEL input: identical for every bank. GOOD end only, labelled as an assumption |

## 4. Stockpile feeders and conveyors

| # | Source, place | Machine, number, period | Failures/yr | Hours each | Planned / waits | Status and weakness |
|---|---|---|---|---|---|---|
| 4a | Venegas 2025, USM thesis, Table 31, PDF p73 | Three vibrating feeders under the coarse stockpile, Franke copper plant, Chile, 36 months | 5.3 / 3.7 / 4.7 (16, 11, 14 events / 3) | 0.90 / 1.03 / 1.13 | Planned apart (Table 28, PDF p67); waits in the tail (PDF p71) | OBS. Heap-leach plant, not a concentrator, about 600 t/h |
| 4b | same | Belt CV009 (best) | 8.3 (25 / 3) | 1.14 | same | OBS |
| 4c | same | Belt CV003 (worst) | 113 (338 / 3) | 0.67 | same | OBS. Trips counted |
| 4d | same | Belts CV005, CV007, CV008, CV010 | 11 / 16 / 23 / 47 | 0.97 / 1.16 / 0.74 / 1.04 | same | OBS |
| 4e | Escalante 2016, annexes, PDF pp123-126 | Apron feeder, 250 kW, 3 yr | 27 (81 / 3) | 0.63 | Planned apart | OBS, trips counted |
| 4f | same | 7 km overland belt to the stockpile, 6,860 kW, 3 yr | 52 (156 / 3); causes of 1 h or more: 10 | 0.64; 1.5 | same | OBS. The 1 h cut is ours |
| 4g | same | 100 m sacrificial belt | 35 (104 / 3); 1 h or more: 6.3 | 0.57; 1.8 | same | OBS |
| 4h | Barabady 2005, Table 4, PDF p75 | Conveyor subsystem, plants 1 and 2, 8 months | 45 and 66 | 1.2 (36.47/30) and 4.6 (203/44) | Not stated | OBS. Several belts together; bauxite |
| 4i | same | Feeder subsystem, plants 1 and 2 | 39 and 61.5 | 2.65 and 1.9 | Not stated | OBS |
| 4j | same, Table 6, PDF p89 | Conveyors; feeders, 1 yr | 72; 35 | 2.2; 1.1 | Not stated | OBS. Part-time running, see 1f |
| 4k | Gamboa 2018, Table 13, PDF p59 | "Belt 1", 2014-2016 | 16.3 to 18.3 (MTBF 536, 480, 520 h) | not given | Not stated | OBS |
| 4l | Mykhei et al. 2026, Appl. Sci. 16, 5697, Table 3, PDF p12 | Conveyors of a mine-type bulk system, 2017-2025 | no rate: number of machines not given | 4.0 mean (13,563.83 / 3,395); median 253 min | "Downtime events", causes mixed | OBS hours only. Not purely repair |

## 5. Concentrate shed and handling

No usable observed rate x repair-time pair was found for a concentrate shed.

| # | Source, place | What it gives | Why it does not suffice |
|---|---|---|---|
| 5a | Rivas 2022, USM, Codelco Andina Larox filter line, PDF p44 (printed 34), Table 5.1 PDF p46 (printed 36); period PDF p42 | 49 failure notices on the filter in 2 Jan-30 Jun 2021 | Notices, not stops; no hours; it is the filter, not the shed |
| 5b | Mykhei 2026, Table 3, PDF p12 | COMPARABLE CLASS: stackers, 500 events, 515.30 h = 1.03 h each, 2017-2025 | Machine count not given, so no rate per machine; open-air bulk stackers |
| 5c | Moly-plant RAM study 2025, Table 8-3 | Concentrate discharge pumps 2023: MTBF 4,176 h / MTTR 3.87 h; 2,088 h / 0.66 h (2.1 and 4.2/yr) | Pumps in a molybdenum plant, 1 year, 1-4 events |
| 5d | Belts and feeders in section 4 | Closest comparable machinery if the shed is modelled as conveyor plus feeder | Assumption, must be labelled |

## Links

- Escalante 2016: https://repositorio.ucsm.edu.pe/bitstreams/2e63eec0-f8a2-4f54-ba58-95d552c33c2a/download
- Barabady 2005: https://ltu.diva-portal.org/smash/get/diva2:990322/FULLTEXT01.pdf
- Gamboa 2018: https://repositorio.upn.edu.pe/backend/api/core/bitstreams/89f857a4-7d9c-4642-937c-8e728229d81b/content
- Callo 2026: https://repositorio.ucsm.edu.pe/bitstreams/bdb99427-36be-4a47-9efb-890ce9b7a7f1/download
- DR Congo: https://ijisrt.com/assets/upload/files/IJISRT26SEP1403.pdf
- Salazar 2024: https://repositorio.uni.edu.pe/bitstream/20.500.14076/28752/1/salazar_rm.pdf
- Aballay & Lillo 2020: https://repositorioacademico.uda.cl/bitstreams/4f1e0deb-2fd4-423e-95e9-f88abf9a5f5f/download
- Aguirre 2023: https://repositorio.usm.cl/bitstreams/2b117535-e4a3-4f38-80cd-2c8562e9ce38/download
- Coelho 2023: https://periodicos.ufes.br/bjpe/article/download/41897/28879/147027
- Moly-plant RAM 2025: repositorio.usm.cl item df2e6d16-2ef6-4a48-aea3-b863b9fbd925
- Venegas 2025: https://repositorio.usm.cl/bitstreams/80018f1c-48fb-4338-8ef1-179629784a3f/download
- Rivas 2022: repositorio.usm.cl item f07b2dca-a12c-488a-bad8-802b42c40938
- Mykhei 2026: https://doi.org/10.3390/app16115697

## Read and rejected

- Nunton 2025 (Continental): identical values every month; monthly hours exceed a month.
- UCSM SAG RCM-II thesis: MTBF 6.67 / MTTR 2.2 without coherent units.
- UNICA Shougang crushing thesis: contradicts its own availability.
- HIGmill thesis (USM): example numbers without units.
- UCSM 140 kTMD thesis: assumed frequencies.
- Lucic 2024 (Los Pelambres SAG): 2023 figures are a plan; 2022 hours have no counts.
- Khoy cement crushing (PMC4687222): failure probabilities only, no repair time.
- Naidoo 2022 (Richards Bay conveyors): component-level times only; not worked through in full.

## Not obtained (nothing used)

- Access-restricted, not pursued: Becerra 2012, Chavez 2008, Valverde (UNI); Collahuasi concentrate filter-press thesis 2017; belt Weibull thesis 2012 (USM).
- Refused or unreachable: core.ac.uk, theseus.fi, UCV KYF-100 flotation cells (bot check), Furuly 2012 (Svea conveyor), UdeC Lasta filters.
- Abstract only: IPB cement ball mill, MTBF 186.39 to 522.07 h, MTTR 3.38 to 1.75 h.
