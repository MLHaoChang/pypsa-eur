# Price notes of session ...u6ubSdNa (read 23 December 2026, not on master)

Working notes with their sources. Decided values are in `u6ubSdNa.md`. 1 SEK (2022) = 0.10378 EUR (2025).

## 220 kV bay (task A, 2026-12-23)
- Ei NVL RP4: R-NR-SF-9-3 (245 kV, 1 brytarfack ledning A) 6,387,845 + R-NR-KF-3-1 514,542 = 6,902,387 SEK -> 716,300 EUR2025 (library rule). Trafo bay R-NR-SF-9-6 5,363,816 + KF-7-1 517,103 -> 610,300. GIS line R-NR-SF-9-16 11,160,299+514,542 -> 1,211,600.
- Spain Circular 7/2025 (BOE-A-2025-26676, 26.12.2025) annex III TI-092P 220 kV 40 kA conventional 751,256 EUR (mean of 2022-24 commissionings; before: 692,402 Orden IET/2659/2015). Annex IV Balearics TI-109B 132 kV 542,977, TI-108B 220 kV 722,917.
- Italy e-distribuzione Guida connessioni Oct 2025 ed 6.0 Sez. I p I5: AIS line bay 220 kV 850 k, 150 kV 730 k (typical). ARERA 142/2026 Tabella 1 (Apr 2026): 150 kV AIS single busbar line bay 348 k, GIS 661 k.
- ACER UIC 2026 (24 Apr 2026) p.53: 220 kV new AIS substations, 15 assets, MEUR/bay: P25 0.80 median 0.93 P75 1.20 min 0.72 max 2.03 (whole substation / bays, HICP adjusted). New GIS 29: 1.40 median.

## Engines (10 MW class) and on-site fuel store: figures for review (2026-12-23)

All in EUR 2025. Danish values: x 1.3358, the library's own factor (343 -> 458.18 EUR/kW). USD 2025 at 1.13 USD/EUR (library rate).
DOUBT: catalogue v17 (p. on financial data) says its prices are 2020 level; technology-data treats them as 2015. If 2020 is right, the library's diesel row
and the engine figures below are about 6 % too high (catalogue's own 2015->2020 factor: 1.0634). Not resolved.

### Engines, installed, EUR/kW
| Item | Value | Range | Mark |
|---|---|---|---|
| Two-fuel, 10 MW class | 655 | 592 - 1,765 | derived from literature |
| Diesel, 10 MW class | 633 | 458 - 1,765 | assumed (gas engine of the same size) |

- DEA Technology Data Energy Plants v17 (May 2025), ch. 51 Natural Gas Engine Plant, 20 x 10 MW: 0.474 M EUR/MW (2030) -> 633; note J: dual fuel +3-4 % of plant cost -> 655 (at 3.5 %); note L: observed 0.443-0.616 -> 592-823, top = dual-fuel plant further from the grid.
- ch. 50 Diesel Engine Farm: 0.343 -> 458 (today's library row): engines of 0.4-2 MW only, <500 h/yr, no best available emission control.
- High end: EKPC Liberty, Kentucky PSC case 2024-00310, application testimony: 12 dual-fuel engines, 214 MW net, $500 M incl. contingency and network transmission; $1,995/kW without network transmission -> 1,765 EUR/kW. Includes a 72 h fuel store (2 x 630,000 gal, concrete containment), 161 kV switchyard, buildings. Spend 2024-2029, not deflated. A 2024 estimate, not a final cost.
- No source found for a 10 MW diesel-only plant.
- Not used: LeighFisher 2016 table 18 diesel 230/250/270 GBP/kW (2014, incl. fuel storage, hours not stated); Schofield 50 MW cap $167 M (search result only, not opened).

### Fuel store, installed, without fuel
| Store | EUR/m3 | EUR/MWh fuel (9.96 MWh/m3) |
|---|---|---|
| 76 m3 (20,000 gal) | 1,012 - 1,403, mid 1,210 | 102 - 141, mid 121 |
| 57 m3 (15,000 gal) | 1,169 - 1,793 | 117 - 180 |
| 38 m3 (10,000 gal) | 1,777 - 2,382 | 178 - 239 |
Proposal: 1,210 EUR/m3 (121 EUR/MWh), range 1,000 - 2,400, ASSUMED. Per litre: 1.21 EUR.
- Source: gas-stationequipment.com installation guide, "2025 public bid records": $4.33-6.00/gal at 20,000 gal. A supplier's evaluation; it does not link the bids. Scope named beside the table: foundation, crane, containment, piping, electrical, permits, commissioning; but it says scope differs bid by bid.
- Checks: NYISO reset 2025-2029 (Analysis Group/1898 & Co.): dual-fuel adder $26.9 M (2024) for 2.5 M gal, 96 h, incl. burner changes -> 2,630 EUR/m3 (1,950 if the $6.9 M fuel is inside; not clear): upper check. IEA Insights 2018 s. 2.3: 110-150 EUR/m3 for new large terminals: far larger scale, not usable here.
- NOT covered: a building around the tank, fuel polishing, fixed fire fighting. No source found; leave those fields empty.

### Hours of supply (gross of unusable volume)
| | 24 h | 72 h |
|---|---|---|
| 3 MW diesel, eff 0.35 | 206 MWh, 20.7 m3 | 617 MWh, 62.0 m3 |
| 10 MW engine, eff 0.44 (assumed) | 545 MWh, 54.8 m3 | 1,636 MWh, 164 m3 |
Cost at 1,210 EUR/m3: 10 MW 24 h 66,300 EUR; 72 h 199,000 EUR. One 3 MW unit's 24 h store is small: use ~2,000-2,400 EUR/m3 -> 41,000-50,000 EUR.
