# Starting data: port with shore power and e-methanol (task 69)

Place (NEW-PLACES-1): Port of Rotterdam, Maasvlakte II container terminals. Collected 31 December 2026.
Sure: **high** = read today in the source's own text; **middle** = secondary source or my own sum from sourced figures; **low** = search snippet only, or a stand-in from another operator or year. "assumed" = no source, reasoning given.
Money: as printed in each source; nothing converted. The template's own money year must be set when these are entered.

## 1. Loads by kind and hour

| Load | Value | Low | High | Source, year | Sure |
|---|---|---|---|---|---|
| Ship at quay, container 5,000–11,999 TEU | 1,150 kW | – | – | [S1] Table A.1 (IMO 4th GHG study figures), 2025 | high |
| Ship at quay, 12,000–14,499 TEU | 1,300 kW | – | – | [S1] Table A.1 | high |
| Ship at quay, 14,500 TEU and larger | 1,400 kW | 600 | 3,000 | [S1] Table A.1; high = right edge of measured per-visit averages for >10,000 TEU (Fig. 3.4, one owner, one port, 2024–25); low = all-fleet average 584–600 kW [S2] | high / middle |
| Worst-case planning figure per ship | 3,417 kW average, 1,500–6,000 | | | EMSA figures as reported by [S2]; EMSA's own table not opened | low |
| Reefer on board, extra draw | 4.38 kW per reefer | | | [S2], 2024; [S1] confirms reefers drive the spread (576 vs 189 reefers on like ships) | middle |
| Reefer in the yard | 2.7 kW per TEU | 1.1 | 4.3 | Fitzgerald 2011 as cited in [S3] ("may vary by approximately 60%") | middle |
| Reefers' share of terminal energy | 40 % | | | [S3] abstract, 2019 | high |
| Quay crane | 6 kWh per move, of which 2 kWh auxiliaries at 30 moves/h | 6 | 12 | [S4] one crane, measured, 2010 (old, one maker); high = NREL 6.5–12 kWh/TEU, snippet only, not opened | middle / low |
| Real terminal's shore energy | 13,000 MWh/yr at APM Terminals Maasvlakte II, almost 7,000 t CO2/yr less | | | [S5], 14 Oct 2024 | high |
| Buildings, lighting, vehicle charging | no public per-terminal figure found | | | not found; assumed 10 % of crane + reefer energy, flat by day | assumed |

**Hourly rule (reproducible, no code):**
1. Ship calls: a list of berth windows. Example: 5 berths, each occupied 60 % of hours (assumed; no public berth-occupancy figure for Maasvlakte was found), stay 24 h (assumed), arrivals spread evenly over the week.
2. Shore power in an hour = sum over connected ships of (Table A.1 kW for the size class + 4.38 kW × reefers on board). First and last hour of a stay: 0 (connecting).
3. Cranes in an hour = moves in that hour × 6 kWh; moves only while a ship is at the berth, 30 moves/h per crane, 4 cranes per ship (assumed).
4. Yard reefers = plugs in use × 2.7 kW, flat; summer factor up to 1.6 (the 60 % spread).
Check: 5 berths × 60 % × 8,760 h × 1.4 MW = 36.8 GWh/yr, against 13 GWh/yr stated for one terminal (several berths, partial fleet). The rule is of the right order; the occupancy and the share of ships that can plug in are the two open values.

## 2. Growth to 2050

| Item | Value | Source | Sure |
|---|---|---|---|
| Shore power start | phased from second half of 2028; three terminals, about 8 km of quay, 35 connection points, more than 100 MVA | Rotterdam Shore Power / ABB / EIB press, search results; ABB and porttechnology pages refused today (503, 403) | low |
| Duty to use shore power | container and passenger ships above 5,000 GT at EU ports by 2030 | [S1] introduction, citing FuelEU Maritime and AFIR; regulation text not opened (EUR-Lex returned empty) | high for the rule as quoted |
| Share of calls that plug in | 2028 20 %, 2030 90 %, then 100 % | assumed; 90 % is the AFIR share in the public summaries, not read in the regulation today | assumed |
| Port traffic | 14,244,954 TEU and 27,384 seagoing calls in 2025 (27,617 in 2024) | Port of Rotterdam key figures, search snippet | low |
| Methanol as ship fuel in Rotterdam | 11,819 t bio-methanol bunkered in 2025 (3,946 t in 2024); total bunkers 9.8 Mt | Port of Rotterdam press, Feb 2026, snippet | low |
| e-methanol contract | 2030 15,000 t/yr, 2040 30,000, 2050 60,000 | assumed: about the 2025 Rotterdam bio-methanol volume, doubling per decade | assumed |

## 3. Equipment there, and the grid connection

| Item | Value | Source | Sure |
|---|---|---|---|
| Grid operator | Stedin (regional) under TenneT | – | – |
| Transport fee, TS level (>1.5 MW), 2025 | 230 €/month fixed; 3.1283 €/kW/month contracted; 4.15 €/kW/month monthly peak; no kWh fee | [S6] Table 3 | high for 2025 |
| Same, per year if peak = contract | 87.3 €/kW/yr | my sum of the row above | middle |
| 2026 and 2027 sheets | not found; ACM: +18 % on average in 2027 | snippet | low |
| Connection above 10 MVA | priced per project | [S6] Table 1 | high |
| Unplanned outage, Dutch average 2024 | all levels 23.9 min/yr; HS 1.7; EHS 0.2; MS 12.5; 0.343 interruptions/yr; mean duration 69.8 min | [S7] | high |
| Template's current default (0.2 % out, 17.5 h/yr, repair 12 h) | several hundred times the Dutch HS + EHS figure; but [S7] is a customer average, not one feeder's record | comparison | middle |
| Existing solar, wind, battery | none assumed on the plot | assumed | assumed |

## 4. Equipment that may be built

Solar, wind, battery, backup generator and electrolyser: take cost and performance from the library; not collected again here.

| Item | Value | Low | High | Source | Sure |
|---|---|---|---|---|---|
| CO2 per t methanol | 1.38 t (exact 1.373) | | | [S8] p. 43–44, and the cost chapter for the exact figures | high |
| Hydrogen per t methanol | 0.19 t (exact 0.188) | | | [S8] | high |
| Electricity per t methanol, whole chain | 10–11 MWh, CO2 supply not included | 10 | 11 | [S8] p. 43–44 | high |
| Output of a 100 MW electrolyser | about 225 t/day | | | [S8] p. 43–44 | high |
| Synthesis plant own electricity | 100 kWh/t (500 kWh/t if H2 and CO2 arrive at low pressure) | 100 | 500 | [S9] ch. 5.2 | high |
| Synthesis plant cost | 0.31 M€ per t/day at 300 t/day (93 M€); one day's tank included; compressors, transformers, utilities, contingency, land not included | | | [S9] Table 2 | high |
| Lower heating value of methanol | 19.9 MJ/kg = 5.53 MWh/t | | | [S9] Table 2 | high |
| Heat lost in synthesis | 22 % of input energy, of which about 20 points usable at 50–100 °C | | | [S9] | high |
| Shore connection, per berth | 3 MVA (100 MVA over 32–35 points) | | 7.5 | snippet; 7.5 MVA is the container limit of IEC/IEEE 80005-1, standard not opened | low |
| Shore connection cost | not found (EIB loan 90 M€ for three terminals, snippet) | | | – | – |

Example size (assumed): 20 MW electrolyser gives 45 t/day at full load (IRENA ratio), 16,400 t/yr; synthesis plant 45 t/day. DEA's cost is for 300 t/day, so it is too low per t/day at this size; the catalogue shows a scale curve (Figure 4) but I did not read values from it.

## 5. Prices and contracts

| Item | Value | Low | High | Source | Sure |
|---|---|---|---|---|---|
| Dutch day-ahead, 2025 average | 88 €/MWh (78 in 2024) | 83.0 | 88 | [S10]; 87.6 [S11, ENTSO-E data]; 83.0 and 86.8 on the same page of [S12] | high |
| Monthly 2025 | May 64.5 to February 125.9 €/MWh | | | [S11] | middle |
| Hours below zero, 2025 | 584 (458 in 2024) | | | [S12] | middle |
| Hourly series | ENTSO-E transparency platform, zone NL; the energy-charts API timed out today, so no file was fetched | | | – | not done |
| e-methanol cost | 800–1,600 USD/t with cheap biogenic CO2; 1,200–2,400 with air capture; 250–630 USD/t by 2050 | 800 | 2,400 | [S8] key findings | high (2021 study) |
| Bought CO2 | 10–50 USD/t biogenic; 300–600 air capture; DEA example uses 100 €/t | 10 | 600 | [S8]; [S9] | high |
| Selling price of shore power and of methanol | not found | | | – | – |
| EU allowance price, 2025 | 73–74 €/t (61–86 in the year) | | | [S10]; [S13] | high |

## 6. Goal, CO2

- Goal: shore power and vehicle energy delivered in time; e-methanol 99 % of the contracted year, make-up within a month (spec, PRODUCT-GOAL-1). No public reliability figure for shore power was found.
- Grid CO2, Netherlands 2025: 262 g/kWh as consumed, 274 g/kWh as produced ([S12], method not stated on the page; middle).
- Ship engines displaced: about 0.54 t CO2 per MWh of shore power (7,000 t / 13,000 MWh, [S5]; middle).
- e-methanol's CO2: origin and price are inputs; counted under the removed-CO2 switch (spec).

## 7. Not done, and the risk

- Free plot on a satellite view, and the picture: not done (owner's condition in NEW-PLACES-1).
- Dutch grid-code rules for a large load: not collected.
- Berth occupancy, ship stay time and plug-in share are assumed; they set the shore-power energy almost alone.
- Crane figure is one maker's 2010 measurement; treat as a placeholder.
- Rotterdam shore-power project figures and port statistics come from snippets; open the port's own pages before they are printed.

## Sources
- [S1] TNO 2025 R12590, "Green Deal Validation – NOx shore power", 30 Nov 2025: https://publications.tno.nl/publication/34645405/HETIDOJD/TNO-2025-R12590.pdf
- [S2] Sustainable Ships, average shore power demand of a containership, 2024: https://www.sustainable-ships.org/stories/2024/average-shore-power-demand-containership
- [S3] van Duin et al., J. Shipping and Trade, 2019: https://link.springer.com/doi/10.1186/s41072-019-0040-y
- [S4] ABB Crane Systems, Port Technology 48, 2010: https://library.e.abb.com/public/c47547763bb5d2a6852577f200706488/2010%20ABB%20Crane%20Systems%20PT48%20Fredrik%20J%20Johanson.pdf
- [S5] Port of Rotterdam, 14 Oct 2024: https://portofrotterdam.com/en/news-and-press-releases/shore-power-sea-going-vessels-apmt-mvii-2028-co2-reduction-almost-7000
- [S6] Stedin, tariffs 2025, large users: https://www.stedin.net/-/media/project/online/files/tarieven/tarieven-2025/tarieven-2025-elektriciteit-grootverbruik.pdf
- [S7] Netbeheer Nederland, reliability results 2024: https://www.netbeheernederland.nl/sites/default/files/2025-04/03.02._betrouwbaarheid_van_elektriciteitsnetten_in_nederland_-_resultaten_2024.pdf
- [S8] IRENA, Innovation Outlook: Renewable Methanol, 2021: https://www.irena.org/-/media/Files/IRENA/Agency/Publication/2021/Jan/IRENA_Innovation_Renewable_Methanol_2021.pdf
- [S9] Danish Energy Agency, Technology Data – Renewable fuels, ch. 5.2: https://ens.dk/media/7824/download
- [S10] European Commission, Quarterly report on European electricity markets, Q4 2025: https://webgate.ec.europa.eu/circabc-ewpp/d/d/workspace/SpacesStore/3fffc5f5-bdc8-45e2-bee3-1f872e9921d0/download
- [S11] euenergy.live, Netherlands 2025: https://euenergy.live/netherlands/2025
- [S12] Electricity Maps, grid review 2025, Netherlands: https://www.electricitymaps.com/grid-in-review-2025/the-netherlands
- [S13] ESMA, Carbon markets report 2026: https://www.esma.europa.eu/sites/default/files/2026-07/ESMA50-481369926-34622_Carbon_markets_report_2026.pdf
