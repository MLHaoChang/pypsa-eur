# Starting data: truck charging depot (task 71)

Place (NEW-PLACES-1): logistics area of Venlo, the Netherlands. Collected 31 December 2026.
Sure: **high** = read today in the source's own text; **middle** = secondary source or my own sum from sourced figures; **low** = search snippet only, or a stand-in from another operator or year. "assumed" = no source, reasoning given.
Money: as printed in each source; nothing converted.

## 1. Loads by kind and hour

| Load | Value | Low | High | Source, year | Sure |
|---|---|---|---|---|---|
| Venlo area as a whole (one map cell, 17 × 20 km), 2035, moderate scenario | 1,210 MWh per week, peak 16.9 MW, peak around midnight, 86–92 % of it depot charging | | | [T1] p. 24–25, Sept 2026 | high |
| Tractor, regional: use, distance, battery (fleet average) | 0.97 kWh/km; 90,348 km/yr; 380 kWh | 0.94 | 0.97 | [T1] Table 4; low = [T2] Table 4 | high |
| Tractor, long haul | 1.04 kWh/km; 92,654 km/yr; 568 kWh | 1.02 | 1.07 | [T1] Table 4; [T2] Table 4 | high |
| Regional tractor, model year 2030 | 0.94 kWh/km; 78,000 km/yr; 300 km/day; 360 kWh | | | [T2] Table 4, Oct 2025 | high |
| Long-haul tractor, model year 2030 | 1.02 kWh/km; 116,000 km/yr; 446 km/day; 600 kWh | | | [T2] Table 4 | high |
| Measured use of tractor-trailers | 0.92–1.50 kWh/km | 0.92 | 1.50 | ICCT fleet study, snippet (the page prints the unit wrongly) | low |
| Charging loss | 15 % (efficiency close to 85 %); real power about 85 % of the charger's rating | | | [T2] section on charger utilisation, citing Verbeek 2025 | high |
| Energy per regional truck per working day, at the meter | 332 kWh (300 km × 0.94 / 0.85) | 282 | 525 | my sum; high = long haul 446 × 1.02 / 0.85 | middle |
| Stay time overnight | 8 h | | | [T2] same section (their assumption) | high |
| Working days | 260 per year (78,000 km / 300 km) | | | my sum from [T2] | middle |
| Offices | not found; assumed 50 kW by day | | | – | assumed |

**Hourly shape.** [T1] section 3.2.1 gives normalised depot profiles, built from several weeks of real operation of several hundred trucks, as share of the day's energy per 15 minutes (a flat day would be 1.04 %):

| Way of charging | Lowest | Highest | Peak ÷ mean | Sure |
|---|---|---|---|---|
| On arrival, chargers up to 150 kW | 0.2–0.3 % at 05–08 h | 1.9–2.4 % around 22 h | 1.8–2.3 | high |
| On arrival, up to 350 kW | 0.1–0.2 % at 05–08 h | up to 2.8 % at 19–21 h, second rise 12–14 h | 2.7 | high |
| Planned to keep the depot's peak low, up to 450 kW | 0.8 % at 05–08 h | 1.2 % at 01–03 h | 1.15 | high |

The curves are printed as figures only; no data file was found in the report. So the template should carry a **stated rule** that rebuilds them, with [T1]'s numbers as the check:
1. Trucks leave between 04:00 and 08:00 and return mainly between 18:00 and 22:00, evenly spread ([T1] p. 8–9: "started between 4:00 AM and 8:00 AM … mainly ending between 6:00 PM and 10:00 PM").
2. Each returning truck needs 332 kWh and is charged at once at 100 kW × 0.85 (regional trucks 50 kW in [T2]) until full.
3. One truck in five also charges 45 minutes around midday (assumed, to give the 12–14 h rise).
4. Managed charging = same energy, spread evenly between return and departure.
Check for 100 regional trucks: 33.2 MWh per working day, mean 1.38 MW, peak 2.5–3.2 MW on arrival, 1.6 MW managed; 8.6 GWh/yr.

## 2. Growth to 2050

| Item | Value | Source | Sure |
|---|---|---|---|
| Electric share of Dutch trucks today | 1.4 % | [T3] logistics chapter, June 2026 | high |
| Dutch trucks electric in 2050, middle scenario | 90 % | [T3] summary | high |
| Dutch depot charging (vans and trucks) | 32,000 points and 0.3 TWh in 2025; 880,000 points and 14.81 TWh in 2050 | [T3] summary table | high |
| EU battery trucks, moderate scenario | 56.5 % of the heavy-vehicle stock by 2045 (3.45 million) | [T1] section on stock results | high |
| EU rule for new trucks | 45 % less CO2 by 2030 | [T2]; regulation not opened | middle |
| Template path, share of a 300-truck depot that is electric | 2027 5 %, 2030 15 %, 2035 35 %, 2040 55 %, 2045 75 %, 2050 90 % | assumed line between 1.4 % today and [T3]'s 90 %; [T3] prints the path as a figure only | assumed |
| Resulting peak, charging on arrival | 2027 0.4–0.5 MW; 2035 2.6–3.4 MW; 2050 6.7–8.6 MW | my sum from section 1 | middle |

## 3. Equipment there, and the grid connection

| Item | Value | Source | Sure |
|---|---|---|---|
| A real site in Venlo | Milence hub at Truck Parking Venlo, opened 7 Dec 2023: 2 chargers of up to 400 kW, 4 bays, 4 more planned; megawatt charging to follow | [T4] | high |
| Same site, today | 8 bays, 4 × 400 kW | Milence location page, snippet | low |
| It is one of six hubs measured by the state road agency (14 months of data, report July 2025) | yes | [T5]; the report itself not opened | middle |
| Grid operator | Enexis; its 2026 tariff sheet was not found | – | – |
| Stand-in fee, Stedin 2025, medium voltage (151–1,500 kW) | 36.75 €/month; 2.025 €/kW/month contracted; 3.10 €/kW/month monthly peak; 0.0198 €/kWh | [T6] Table 3 | low (other operator, 2025) |
| Stand-in fee above 1,500 kW (transformer level) | 230 €/month; 3.7917 and 5.30 €/kW/month; no kWh fee | [T6] | low |
| One-off connection fee | 1.75–5 MVA 330,000 €; 5–10 MVA 445,000 €; above: per project | [T6] Table 1 | low |
| Limited connection | 32 % of the connections that fit the logistics fleet are too small for the 2030 level; for more than 70 % of trucks no grid capacity is free in the coming years | [T3] grid-congestion table, citing CBS 2025 and TNO 2025 | high |
| Limburg | waiting list for offtake; TenneT freed 130 MW in January 2026; new bottlenecks reported November 2026 | snippets | low |
| Template connection | 1.5 MW firm from 2027, more only from 2032 | assumed, to make the limit bind as [T3] describes | assumed |
| Unplanned outage, Dutch average 2024 | medium voltage 12.5 min/yr; all levels 23.9 min/yr; 0.343 interruptions/yr; mean 69.8 min | [T7] | high |

## 4. Equipment that may be built

Solar, battery and backup generator: take from the library; not collected again.

| Item | 2025 | 2030 | 2050 | Source | Sure |
|---|---|---|---|---|---|
| Megawatt charger, hardware, low case | 336.6 k€/MW | 303 (printed "3030", a misprint) | 199 | [T8] Table 1, June 2025 | high |
| Megawatt charger, hardware, high case | 460 k€/MW | 437 | 356 | [T8] | high |
| Installation, low–high | 94.5–114 k€/MW | 85.1–108 | 55.8–88 | [T8] | high |
| Grid connection of a station (4–8 chargers of 1 MW) | 900 k€, flat (German rule of thumb: 150 €/kW at 60 % at once) | 900 | 900 | [T8] | high, German |
| Yearly running cost | 3 % of the investment | | | [T8] | high |
| Depot charger 50–150 kW, cost | not found | | | – | – |
| Charger sizes | overnight 100 kW (long haul), 50 kW (regional); megawatt standard 440 kW to 3.75 MW, 750 kW typical | | | [T2] charging-technology section | high |
| Charger use | overnight 33 % of time, 24 % by energy; public fast 15 % | | | [T2] utilisation section | high |

Gap: [T8] prices megawatt chargers for public stations. A depot mostly needs 50–150 kW units, for which no opened source gave a cost; the megawatt figure per MW is a stand-in and probably too low per kW for small units.

## 5. Prices and contracts

| Item | Value | Low | High | Source | Sure |
|---|---|---|---|---|---|
| Dutch day-ahead, 2025 average | 88 €/MWh (78 in 2024) | 83.0 | 88 | [T9]; 87.6 on euenergy.live (ENTSO-E data); 83.0 and 86.8 on one page of [T10] | high |
| Hours below zero, 2025 | 584 | | | [T10] | middle |
| Hourly series | ENTSO-E transparency platform, zone NL; not fetched today | | | – | not done |
| Price charged to trucks, Dutch energy tax | not found | | | – | – |
| Cost of megawatt charging per kWh, early years | 0.173 €/kWh in 2025, falling to 0.034 by 2050 (low-cost case) | 0.034 | 0.173 | [T8] results text | middle |

## 6. Outages, goal, CO2

- Goal: charging energy delivered in time (spec). Assumed start: 99 % of trucks full at their departure hour; no public figure found.
- Public minimums that frame it: safe parking areas need two 100 kW points by 2027 and four by 2030; urban nodes 900 kW in 2025 and 1,800 kW by 2030 ([T2] introduction, summary of the EU rule; regulation text not opened).
- Grid CO2, Netherlands 2025: 262 g/kWh as consumed ([T10], method not stated on the page; middle).
- Diesel displaced per km: not found today (the Dutch emission-factor list returned 404).
- Charger outage rates: not found.

## 7. Not done, and the risk

- Free plot on a satellite view, and the picture: not done.
- Enexis tariffs and the Venlo waiting list: not found; the fee rows are another operator's 2025 sheet.
- The hourly shape rests on a rule checked against printed figures, not on a data file; ask the authors of [T1] for the 15-minute series, or use the road agency's measured hub data once its report is opened.
- The growth path between today and 2050 is an assumed line.
- No cost for depot-size chargers.

## Sources
- [T1] ICCT and Fraunhofer ISI, Spatiotemporal analysis of electric truck charging demand in Europe, Sept 2026: https://theicct.org/wp-content/uploads/2026/09/ID-649-–-EU-spatiotemporal-analysis_report_final-1.pdf
- [T2] ICCT, Charging infrastructure needs for battery electric trucks in the EU by 2030, Oct 2025: https://theicct.org/wp-content/uploads/2025/10/ID-476-–-EU-BETs_report_final.pdf
- [T3] ElaadNL, Outlook Mobiliteit 2026: https://elaad.nl/wp-content/uploads/downloads/Outlook_Mobiliteit_2026.pdf
- [T4] Milence, 7 Dec 2023: https://milence.com/newsroom/milence-starts-operations-and-opens-the-first-charging-hub-for-heavy-duty-vehicles-in-venlo-the-netherlands/
- [T5] Rijkswaterstaat, Living Lab Heavy-Duty Charging Hubs: https://www.rijkswaterstaat.nl/en/projects/international-projects/living-lab-heavy-duty-charging-hubs
- [T6] Stedin, tariffs 2025, large users: https://www.stedin.net/-/media/project/online/files/tarieven/tarieven-2025/tarieven-2025-elektriciteit-grootverbruik.pdf
- [T7] Netbeheer Nederland, reliability results 2024: https://www.netbeheernederland.nl/sites/default/files/2025-04/03.02._betrouwbaarheid_van_elektriciteitsnetten_in_nederland_-_resultaten_2024.pdf
- [T8] Plötz et al., Future demand and costs of megawatt charging, EVS38, June 2025: https://publica-rest.fraunhofer.de/server/api/core/bitstreams/c7b00dbe-d594-4ccf-9e01-6f70eecb5ca0/content
- [T9] European Commission, Quarterly report on European electricity markets, Q4 2025: https://webgate.ec.europa.eu/circabc-ewpp/d/d/workspace/SpacesStore/3fffc5f5-bdc8-45e2-bee3-1f872e9921d0/download
- [T10] Electricity Maps, grid review 2025, Netherlands: https://www.electricitymaps.com/grid-in-review-2025/the-netherlands
