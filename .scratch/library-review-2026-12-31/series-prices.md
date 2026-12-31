# Price and growth series: history and published outlooks (31 December 2026)

Two tables go with this note:
- `series-prices.tsv`: 1,872 rows that may be shipped (778 measured, 521 country release, 221 study, 352 own conversions marked "estimate").
- `series-prices-private.tsv`: 193 rows whose source restricts redistribution (Energinet hourly prices, Statnett, German transmission operators, Methanex). Internal use only; keep it out of the public repository.

Every value was read in a file or page opened today. Own conversions sit in separate rows named "converted" and state the factor. Money years differ by source (2015, 2018, 2020, 2024, 2025, 2026, nominal) and are in the table. Nothing was re-based.

## What exists, by item

| Item | History | Outlooks in the tables | To year |
|---|---|---|---|
| Power price, 11 countries | Ember monthly file, 2015 to 2026 (UK from June 2016) | Danish Energy Agency (DK, DE, NL, south NO, SE3, SE4, GB); DESNZ (GB, low, central, high); ECB (euro area); Statnett (private) | 2050 |
| Gas | World Bank 2010 to 2026; ECB file 2010 to 2025 in EUR/MWh | ECB with three alternative scenarios (2029); World Bank (2028); TYNDP 2026; Danish Energy Agency; DESNZ A, B, C; NESO; NEP, Statnett (private) | 2050 |
| CO2, EU ETS 1 | ECB file 2010 to 2025 | ECB (2029); Danish Energy Agency yearly; TYNDP 2026; NEP, Statnett (private) | 2050 |
| CO2, ETS 2 | none (starts 2028) | ECB 2028 and 2029; Danish Energy Agency yearly | 2050 |
| CO2, UK | NESO 2015 to 2024 | DESNZ traded carbon values, low, central, high; NESO | 2050 |
| Diesel | Commission oil bulletin, weekly since 2005, with and without tax | ECB refined diesel (2029); Danish gas oil; TYNDP light oil | 2050 |
| Hydrogen | none found | TYNDP 2026 import costs; NEP 2025 and 2027 (private) | 2050 |
| Ammonia | urea only, as a proxy (World Bank) | TYNDP "hydrogen shipped as ammonia" only | 2050 |
| Methanol | Methanex European contract price 2010 to 2026 (private) | TYNDP 2026 e-methanol import cost | 2050 |
| Inflation | Eurostat, 10 countries and two aggregates; ONS for the UK | ECB 2026 to 2029 with scenarios; UK deflator to 2050 | 2029 / 2050 |
| Interest | ECB deposit and main rates, Euribor, 10-year yields by country, Bank Rate | ECB market path to 2029 | 2029 |
| Data centres | 2024 (GB), 2026 (DK) | Denmark yearly (two editions); GB four pathways yearly; Germany 2040 and 2045 (private) | 2050 |
| Transport | 2024 (GB, DE) | Denmark yearly, incl. domestic shipping; GB 2035 and 2050 with trucks apart; Germany (private) | 2050 |

## Best default per item, with the reason

1. **Power price history:** Ember monthly file (CC BY 4.0, one stable CSV, all 11 countries).
   Germany: 31.8 (2015), 30.4 (2020), 234.5 (2022), 78.5 (2024), 89.7 (2025), 131.0 (2026) EUR/MWh. December 2026 is a part month.
   It matches my own hourly count from Energinet (2024: 79.6 over a UTC year).
2. **Power price outlook:** Danish Energy Agency, 2026 edition (free file, 2026 money, seven zones, hourly model prices).
   Germany 83 (2030), 72 (2035), 64 (2050) EUR/MWh; west Denmark 76, 68, 59; the Netherlands 92, 79, 68.
   Low and high: use the UK file's spread (-23 % and +27 % around central in 2030) until a continental one is found.
   Statnett sits lower: about 50 from 2035, range 35 to 80. Offer both; the gap between them is the uncertainty.
   Nothing found for France, Spain, Italy, Poland, Belgium.
3. **Gas:** ECB file for history and to 2029 (59.1 in 2026, 67.8 in 2027, 39.4, 28.9; severe case 149 in 2027).
   After 2029, TYNDP 2026 for a European default (33 to 37 EUR/MWh on lower heating value, 2024 money, plus and minus 10 %).
   Lower alternatives to offer: Danish Energy Agency 24 to 33; DESNZ central 27 to 29 with 13 to 48 as low and high.
4. **CO2:** ECB file to 2029 (79.7, 86.6, 89.6, 92.9 EUR/t). After that the sources split by a factor of two:
   TYNDP 2026 (the Commission's recommended values) 97.5, 197.5, 297.5, 502.7 for 2030, 2035, 2040, 2050 (2024 money);
   Danish Ministry of Finance 107, 134, 169, 276 (2026 money); Statnett about 100 flat, 70 in its low case.
   Default: the Danish path as central, TYNDP as high, Statnett's 70 as low. The reason: it is the only yearly series and sits between the others.
5. **Diesel:** oil bulletin without tax for history (0.53 in 2015, 1.09 in 2022, 0.76 in 2025, 1.12 EUR/litre in 2026).
   Outlook: Danish gas oil at plant, 0.74 falling to 0.53 in 2030, then 0.63 to 0.64 EUR/litre. Taxes and pump margin must be added.
6. **Hydrogen:** no measured price series exists that may be shipped. Default to TYNDP 2026 pipeline import, 3.6 falling to 3.2 EUR/kg, and say that it leaves out the electrolyser's investment.
   Shipped as ammonia: 7.5 falling to 6.0 EUR/kg.
7. **Methanol and ammonia:** TYNDP e-methanol 279 falling to 202 EUR/MWh. Fossil methanol history only from one maker's list price. Ammonia: no usable series.
8. **Inflation and interest:** Eurostat and ECB series; ECB projection to 2029 (3.1, 3.1, 2.3, 2.0 %), then 2 % as the ECB's target, marked as an assumption.
9. **Demand growth:** take the national release of the country. Denmark data centres 1.8 TWh (2026), 4.7 (2030), 12.6 (2040), 15.4 (2050).
   Great Britain 7.6 (2024), 22.8 (2030), 65.3 (2050), range 30 to 71.

## One older edition against what happened

| Item, year | Older outlook | What happened |
|---|---|---|
| Gas, 2025 | Danish 2018 edition: 20 EUR/MWh (2018 money, lower heating value). EU Reference Scenario 2020: 17 (2015 money) | 36.2 (ECB) |
| Gas, 2026 | NESO, July 2025: 32.4 | 59.1 |
| CO2, 2025 | Reference Scenario 2020: 26.5 EUR/t (2015 money). Danish 2018 edition: 20 | 73.9 |
| Power, Denmark, 2025 | Danish 2020 edition: 50 EUR/MWh (2020 money) | 81.8 |
| Data centres, Denmark, 2040 | 2025 edition: 26.8 TWh | 2026 edition: 12.6 TWh |

Every older price outlook was too low, by a factor of 1.6 to 3.7, and the data-centre outlook was halved within one year. This is the case for showing low and high beside every central line.

## Hourly prices

**Where history comes from, and the licence:**
- **Energinet, Energi Data Service:** free API, hourly from 1999 to 30 September 2025 (`Elspotprices`), 15 minutes after that (`DayAheadPrices`). It holds Denmark and its neighbours, Germany included.
  Its terms put the site under CC BY 4.0 and then list "Day-Ahead Prices" and "Elspot Prices" as excluded. The hourly prices may be used internally and may not be shipped.
- **SMARD (Bundesnetzagentur):** CC BY 4.0 for its downloads, free JSON without a key. The page adds that the licensing of wholesale prices is under examination in the "HEDWIG" proceedings. Treat German hourly prices as not cleared.
- **ENTSO-E transparency platform:** all 11 countries, free API with a personal token. The terms page could not be opened today. ENTSO-E's notice of February 2019 says the operators release their data "under an open data licence" and names none. Not confirmed.
- **Ember:** daily and monthly means under CC BY 4.0. This is the one price history that can ship today.

**What the hours looked like (own count, private table):**
Germany had 1.4 % of hours below zero in 2015, 3.4 % in 2023, 5.2 % in 2024 and 8.0 % in January to September 2025.
Hours below 10 EUR/MWh rose from 3.3 % to 13.4 %.

**How published studies make a future year:**
- They run an hourly dispatch model of the market over historical weather years. They do not scale a past price curve.
- Danish Energy Agency: weather years 1995, 2008 and 2009, weighted 0.23, 0.37 and 0.40. It publishes all 8,760 model prices per zone for 2030, 2035 and 2050 (file `ens.dk/media/8869`).
  West Denmark 2030: mean 569 DKK/MWh, 5 % of hours below 75, 13 % above 1,000. No hour is below zero, because the model has no bids below cost.
  It also gives what wind and solar earn: solar 56 % of the mean price in 2030 and 50 % in 2050; onshore wind 89 % and 73 %.
- Statnett: prices near zero in 15 to 25 % of hours from 2030 to 2060, below 25 EUR/MWh in 45 to 50 %, gas plant setting the price in about 40 %.
- The German network plan and TYNDP use the same method and publish no hourly prices that I found.
- For the tool: ship the Danish model hours as the shape, scaled to the chosen yearly mean, and state that negative hours are absent.

## Gaps

- **IEA:** iea.org answered 403 to every request, and a second try was stopped by the session's safety check. No IEA row was read at the source.
  IEA prices appear only as used by others (German plan 2027: Net Zero prices; Denmark: Stated Policies trend). The owner can download the free World Energy Outlook 2026 dataset by hand.
- **The Commission's recommended parameters:** not opened; the values are taken as TYNDP 2026 restates them.
- **Hydrogen and ammonia history:** ACER's hydrogen report gave 503. The Hydrogen Bank page shows no prices. Read through search only and not in the tables: about 8 EUR/kg to produce (ACER 2025); third auction bids 0.44 to 3.49 EUR/kg of support.
- **Countries with no national outlook found:** France, Spain, Italy, Poland, Belgium, Sweden (only as seen from Denmark), the Netherlands (same).
- **Ports:** only Danish domestic shipping (119 GWh in 2026, 329 in 2029); no port outlook found. **Statnett's money year** is not stated; its central gas value is in a chart that was not read. No official interest path after 2029 was found.
- **Not converted to one money year.** The library needs one rule (Eurostat index, which is in the table) before the lines share a chart.

## Licence limits and update routes

| Source | May it ship? | Stable file or API |
|---|---|---|
| Ember | yes, CC BY 4.0 | one CSV, same address |
| World Bank | yes, CC BY | address changes each edition; linked from the commodity page |
| Eurostat, ECB | yes, source named | APIs with fixed series keys; ECB projections file four times a year |
| Commission oil bulletin, Reference Scenario | yes, CC BY 4.0 | one workbook, address has changed before |
| DESNZ, ONS | yes, Open Government Licence | new address each edition (yearly) |
| Danish Energy Agency | likely yes; no licence text in the files; confirm with the publisher before shipping | yearly, new media number; page lists all editions back to 2018 |
| TYNDP 2026, NESO | likely yes; licence not read in the file; confirm before shipping | every two years; yearly |
| Bank of England | source named; terms not read | CSV address with the series code |
| Energinet hourly prices | no (excluded from CC BY) | API |
| SMARD hourly prices | unclear (under examination) | JSON |
| Statnett, German network plan | no open licence; cite single figures | PDF every two years |
| Methanex | no, all rights reserved | workbook, new address monthly |
| IEA | not opened; the free dataset has its own terms | by hand |

## What was checked a second time

- TYNDP 2026 table 6 read again in the text; DESNZ gas table against the report's own sentence (71, 42, 120 pence per therm in 2030).
- ECB gas and CO2 paths: same numbers in the web table and the workbook; my yearly means of the quarterly scenarios equal the stated baseline.
- Danish hourly prices: my mean (569) equals the published rounded mean (570). Ember against Energinet, and my World Bank conversion (36.1) against the ECB (36.2), for 2025.
