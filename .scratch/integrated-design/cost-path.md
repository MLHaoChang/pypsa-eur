<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Cost per purchase year (input for P5)

Today the 2027, 2030 and 2035 candidates of the staged templates carry the same cost. The defaults pack already takes its values from technology-data v0.14.0, which ships one file per year, so a path needs no new source.

Investment cost, from `outputs/costs_<year>.csv` of [technology-data v0.14.0](https://github.com/PyPSA/technology-data/tree/v0.14.0/outputs), row `investment`, read on 22 December 2026:

| Technology (row name) | Unit | 2025 | 2030 | 2035 | 2040 |
|---|---|---|---|---|---|
| `solar-utility` | EUR/kW | 594.86 | 482.48 | 442.93 | 403.38 |
| `onwind` | EUR/kW | 1,438.88 | 1,383.31 | 1,344.57 | 1,305.83 |
| `battery storage` | EUR/kWh | 250.03 | 189.86 | 157.77 | 125.68 |
| `battery inverter` | EUR/kW | 287.47 | 213.93 | 173.82 | 133.71 |
| `electrolysis` | EUR/kW | 2,263.20 | 1,886.00 | 1,697.40 | 1,508.80 |
| `fuel cell` | EUR/kW | 1,602.96 | 1,469.38 | 1,369.20 | 1,269.01 |
| `OCGT` | EUR/kW | 593.90 | 581.39 | 573.58 | 565.77 |
| `CCGT` | EUR/kW | 1,142.11 | 1,108.72 | 1,098.70 | 1,088.68 |
| `Haber-Bosch` | EUR/kW NH3 | 2,048.15 | 1,842.99 | 1,675.19 | 1,507.38 |
| `hydrogen storage tank type 1 including compressor` | EUR/kWh | 68.13 | 60.05 | 48.11 | 36.17 |

Mostly from the Danish Energy Agency's catalogues; electrolysis cites private communications and the IEA.

**Open for P5 and the finance gatekeeper:**

- Which row each candidate uses, checked against the pack's own value for its year. Diesel gensets: not looked up beyond `oil`.
- 2027 lies between two files: linear between 2025 and 2030 is an assumption and must be marked.
- The money year of these files against the pack's (MONEY-YEAR-1). I did not check it.
- Transformers, cables and switchgear: path below. UPS: no source found, constant, marked.
- The user can change every value. A user's own cost is never overwritten by the path.

## Grid equipment: prices and path

Read at the sources on 22 December 2026.

**Sources.** [EI] Swedish regulator, *Normvärdeslista elnät 2024-2027*, 13 October 2023, sheet "NVL RP4", [xlsx](https://ei.se/download/18.61d7efeb18b048db98c4e48/1697184391450/Normv%C3%A4rdeslista-2024-2027.xlsx); a price list without pages, so the row code is given. [DEA] Danish Energy Agency, *Technology Data for Energy Transport*, [PDF](https://ens.dk/media/7680/download). [IEA] *Building the Future Transmission Grid*, February 2025, [report](https://www.iea.org/reports/building-the-future-transmission-grid). [NEP] German grid operators, *Kostenschätzungen NEP 2037/2045 (2023)*, second draft, [PDF](https://www.netzentwicklungsplan.de/sites/default/files/2023-06/NEP_Kostenschaetzung_NEP_2037_2045_V2023_2_Entwurf.pdf). [ACER] *Unit Investment Cost Indicators*, [2023](https://www.acer.europa.eu/sites/default/files/documents/Publications/UIC_report_2023.pdf) and [2026](https://www.acer.europa.eu/sites/default/files/documents/Publications/ACER-2026-Unit-Investment-Cost-Indicators.pdf).

EI prices are in 2022 SEK and include transport, foundation, cable terminations, installation, design and project management; no bays, no neutral-point equipment. Converted by the library's own rule: 1 SEK (2022) = 0.10378 EUR (2025), `docs/superpowers/research/2026-10-12-campus-asset-reference-costs.md`.

**The library already has 132/33 kV up to 100 MVA and 110/20 kV up to 63 MVA from [EI].** Nothing to search there. Missing are the larger ones with 11 or 20 kV on the low side:

| Size | [EI] class, row | SEK (2022) | EUR (2025) |
|---|---|---|---|
| 40 MVA | 52/12-24 kV, R-NR-T-2-7 | 9,967,730 | 1,034,500 |
| 63 MVA | 52/12-24 kV, R-NR-T-2-8 | 12,347,704 | 1,281,400 |
| 40 MVA | 123-145/12-24 kV, R-NR-T-4-5 | 11,692,751 | 1,213,500 |
| 80 MVA | 123-145/12-24 kV, R-NR-T-4-7 | 15,936,674 | 1,653,900 |
| 100 MVA | 123-145/12-24 kV, R-NR-T-4-8 | 19,166,700 | 1,989,100 |
| 120 MVA | 123-145/12-24 kV, R-NR-T-4-9 | 21,326,638 | 2,213,300 |
| 120 / 150 / 200 MVA | 123-145/36-52 kV, R-NR-T-5-9 / 5-11 / 5-12 | 23,339,343 / 25,460,825 / 32,624,937 | 2,422,200 / 2,642,300 / 3,385,800 |

**The data centre's second site transformer** (33/11 kV, 80 MVA in the template):

- No list prices 33/11 kV above 25 MVA. Use **EUR 1,653,900**, the 80 MVA unit of the higher voltage class, **marked assumed**. It is probably somewhat high: at 40 and 63 MVA the 52 kV class costs 15 % less than the 123-145 kV class.
- Plus one bay each side from the library (`sg_33_25p0` 69,000, `sg_11_25p0` 40,300): **EUR 1.76 million** together. Both are prices of feeder bays. 80 MVA at 11 kV is 4,200 A, so the 11 kV bay is probably dearer and may not exist as one bay: for the grid checks (issue 09).
- The unit on offer need not be 80 MVA. It must carry the load behind it, about 36 MW here, so 40 MVA may do (EUR 1,034,500, marked assumed, also for its class): size from the load and the grid checks.
- **Finding, not changed:** the library's own extrapolation (`tr_33_11_40`, EUR 1,360,800, marked assumed) lies above the published 40 MVA units of both higher classes (1,034,500 and 1,213,500), and its formula gives 2.09 million at 80 MVA. A new pack version should take the published ones.

**Path per purchase year.** [DEA] page 64, table 9, is the only published path found for transformers; page 63, table 7, for substations. Constant prices, unchanged until 2030, then falling in a straight line to 2050. That fall is DEA's own assumption (page 63), so every value from it is marked assumed. Suppliers it asked see no fall in the near future (page 57). Take the factor, not DEA's price level:

| Purchase year | Transformers (table 9) | Switchgear (table 7), cables (page 61, same rule) |
|---|---|---|
| 2025, 2027, 2030 | 1.00 | 1.00 |
| 2035 | 0.92 | 0.96 |
| 2040 | 0.83 | 0.92 |
| 2050 | 0.67 | 0.83 |

- The 80 MVA unit in 2035: 1,653,900 x 0.92 = EUR 1,521,600.
- [DEA] contradicts itself: table 9 rests on a 50 % rise until 2025, its text and table 8 say 20 %. With 20 % transformers would have the right-hand column. In 2035 that is 4 % of the price.
- Range: plus or minus 30 % ([DEA] page 63).

**From 2022 to today.** The figures above are in 2025 money already: the library's factor holds Eurostat's producer price index for electric motors, generators, transformers and switchgear (NACE C27.1, euro area). Read again on 22 December 2026, 2022 = 100:

| Index | 2025 | Latest month | Latest against 2025 |
|---|---|---|---|
| Eurostat `sts_inppd_a` / `sts_inppd_m`, C27.1, EA20, domestic, 2021 = 100: 109.2, 120.2, 124.2 | 110.1 | 113.7 (October 2026) | +3.3 % |
| same, C27.11 without switchgear: 111.1, 120.3, 124.3 | 108.3 | 111.9 (October 2026) | +3.3 % |
| US producer prices, power, distribution and special transformers only, [PCU335311335311](https://fred.stlouisfed.org/series/PCU335311335311): 396.3, 442.7, 482.7 | 111.7 | 121.8 (November 2026) | +9.0 % |

- **Recommended:** keep one money year, 2025, as everywhere in the library, and let issue 29 bring it to the project's year. Not a second index for transformers alone: that would break the one conversion of 2 % a year (owner). **Finance gatekeeper (3), 22 December: yes.** Also: DEA's factors are taken, marked assumed, before any inflation, in a straight line between the years, none after 2050; the page says that the fall is the agency's own assumption and that suppliers it asked see none soon.
- **Beside the figure:** "price list of 2022, in 2025 money by Eurostat's index", and that today's price may be higher and a supplier's offer should replace it; the range of 30 % alone hides that the risk is mostly upwards. In October 2026 money the 80 MVA unit is EUR 1.71 million, with the US index 1.80 million in November 2026 (the US index only for its rise from 2025).
- The library's note gives 108.6 and 119.8 (factor 1.1031); today's table gives 1.1007. Eurostat has revised it; 0.2 %, no change needed.
- Eurostat has no index for transformers alone in these tables, and motors and generators sit in it too. It rose 23 % from 2019 to 2024 (C27.1 and C27.11), [IEA] says about 75 % for power transformers. So the index may understate large units.

**Checks and risk.**

- [IEA] page 8: power transformers about 75 % dearer than in 2019, in real terms; page 26: single units up to 2.6 times, with the sharp rise since 2022. [EI] is from 2022 and the index above adds only 10 % to 2025, so **today's price may be higher than these.** An offer from a supplier replaces them; the user can enter it.
- [ACER] 2023, page 42, table 11: 150/60 kV EUR 1.21 million on average (3 units); 2026, table I.3: 150/50 kV 1.52 million (5 units). Same order; the sizes are not given.
- [NEP] page 2: 220/110 kV EUR 18,000 per MVA, 380/110 kV 21,000. Much larger units, not usable at 80 MVA. A 110 kV transformer bay EUR 2.0 million, against 343,600 in the library ([EI] bay with control): a wide gap that is not explained here; the scope may differ.
