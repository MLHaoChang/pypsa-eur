# Time series for rules, tariffs, reliability and policy (31 December 2026)

Two tables, same twelve columns:

- `series-rules.tsv`: 171 rows. Laws, regulator decisions, authority statistics and sources with an open licence.
- `series-rules-private.tsv`: 445 rows. Sources that reserve rights or state no licence (operators' price sheets, CEER, Netbeheer Nederland, Elia, Energinet, press). Each row names its terms. Keep this file out of the public repository.

24 rows say NOT READ, NOT FOUND or NOT OPENED in place of a value. They mark where a series exists and was not taken.
Downloaded files are in `dl_series/`.

## How I split the two files (a judgement, please confirm)

- Main file: EU law, national gazettes, regulator decisions (ACM, CRE, ARERA, CNMC), Bundesnetzagentur statistics, NESO (its data portal has an open licence; the PDFs carry no licence text).
- Private file: everything from a company or association that states "all rights reserved" or nothing.
- The numbers themselves are regulated prices or official statistics, so they are facts. The doubt is about copying tables, not about citing values. Bundesnetzagentur and NESO sit in the main file on that reasoning; move them if you want the strict reading.
- Licence notes marked "not re-read today" come from memory of the sites' legal pages, not from a page opened in this pass.

## What exists, by group

### 1. Grid tariffs for large users

| Country | Years with values read at source | Forecast or announced | Stable file or API |
|---|---|---|---|
| Germany, four operators' common sheet | 2023, 2025, 2026, 2027 (final) | 2027 "without subsidy" sheet; 2024 preliminary only | PDF per year, address changes; no API |
| Netherlands, TenneT | 2023 to 2027 (ACM decisions) | none beyond 2027; new method 2027 to 2031 | one PDF per year at acm.nl, steady name pattern |
| Netherlands, Liander above 2 MW | 2026, 2027 (from the money review) | none | xlsx per year |
| Italy | 2016 to 2026, one page | none | one ARERA page with all years |
| France | grid of 1 August 2026 (TURPE 7 HTB) | yearly step each 1 August to 2028 by formula | CRE decision PDF per year |
| Spain | 2026 unit tolls (hearing version) | regulator's own projection 2027 to 2031 by tariff group | BOE, with an open API |
| Great Britain | 2026/27 final | 2027/28 draft; five-year view to 2031/32 | NESO tables file; quarterly forecasts by licence duty |
| Denmark | 2024, 2026 | Energinet forecast 2025 to 2027; ceiling 12.5 øre/kWh to 2030 | PDF per year |
| Sweden | 2027 statement only | none | web page |
| Belgium | 2026, 2027 from a search extract, not opened | four-year grid 2024 to 2027 fixed in advance | Elia PDF (refused this client) |
| Poland | one levy, from press | none | not found |

Levies in Germany, 2023 to 2027, read at source: CHP levy, offshore grid levy, surcharge for special grid use.

### 2. Grid codes

A time line of 17 rows: EU (RfG, DCC and their successors), Germany (VDE-AR-N 4110, 4120, 4130), Spain, the Netherlands, Ireland, Great Britain, Denmark, France, Italy. Eight rows rest on the gridrules review of today, which read the texts. The rest are search results only and say so.

### 3. Reliability

- CEER and ECRB, 7th benchmarking report (2022): planned and unplanned minutes and number of interruptions per customer, 2010 to 2018, for Belgium, Denmark, France, Germany, Great Britain, Ireland, Italy, Poland, Spain, Sweden. 351 values taken.
- Germany, Bundesnetzagentur: 2006 to 2024, minutes and number of interruptions, low and medium voltage. 57 rows.
- Netherlands, Netbeheer Nederland: 2024, planned and unplanned.

### 4. Policy targets

Read in the EU texts: renewable share 2030, hydrogen quota for industry 2030 and 2035, truck charging duty 2025, 2027, 2030, shore power duty for ports and ships, ship fuel path to 2050. The 2040 climate target (90 %) is from search results only.

## What the series show (figures read at source)

1. **Germany, extra-high voltage, 2,500 hours and more:** 72.49 EUR/kW/year (2023), 127.74 (2025), 53.06 (2026), 59.91 (2027). The fall in 2026 is a federal subsidy of 6.5 bn EUR; 2027 has 5.525 bn EUR. Without it 2027 would be 110.28. A plan to 2060 needs both paths: the subsidy is funded for 2027 to 2029 only (search result).
2. **Netherlands, TenneT 110/150 kV contracted kW:** 41.04 (2023), 73.52 (2024), 73.46 (2025), 65.62 (2026), 79.66 (2027). Nearly double in four years, and not a steady climb.
3. **Great Britain, residual charge for the largest transmission sites:** 20,829 GBP per site per day in 2026/27, 27,238 in the 2027/28 draft. Total revenue forecast 9.47 bn GBP (2027/28) to 13.80 bn GBP (2031/32).
4. **Italy, capacity charge at high voltage:** 22.33 EUR/kW/year (2022) to 29.40 (2026), with a peak of 30.26 in 2025.
5. **Spain:** the regulator projects the average toll above 145 kV from 4.13 EUR/MWh (2025) to 6.40 (2031), +55 %. In its high-demand case the 72.5 to 145 kV toll falls from 6.16 to 4.06.
6. **Germany, surcharge for special grid use:** 0.417 ct/kWh (2023) to 2.027 (2027) on the first GWh. Above 1 GWh a site pays 0.050 or 0.025 ct/kWh, so for 10 to 100 MW it hardly matters.
7. **Denmark:** from 2026 a transmission-connected user pays a capacity charge (59,187 DKK/MW/year) and no energy grid tariff. Energinet's 2024 forecast for 2026 (13.7 øre/kWh) missed the outcome (11.5) by 16 %.
8. **Reliability, Germany:** 14.90 minutes (2010) to 11.68 (2024). Netherlands 2024: 23.9 unplanned plus 23.3 planned minutes; planned is 88.6 % above its five-year mean.
9. **Spread across countries, unplanned without exceptional events, 2018:** Germany 13.91, Denmark 17.30, Great Britain 39.64, Italy 50.30, France 50.78, Spain 59.40, Poland 138.67 minutes.

## What to take first

1. TenneT 2023 to 2027 and the German common sheet 2023 to 2027, with the "without subsidy" sheet as the high case. Regulator decisions and four numbers a year.
2. ARERA's page: eleven years in one place, the cheapest long series found.
3. NESO's five-year view from its tables file: the only official tariff forecast beyond two years, apart from Spain's.
4. Spain's regulator projection 2027 to 2031 as low and high cases.
5. Bundesnetzagentur 2006 to 2024 and the EU duty dates (truck charging 2025, 2027, 2030; shore power 2030; hydrogen quota 2030, 2035).
6. Three fields on every tariff and rule: release year, valid from, kind. Forecasts go stale fast (finding 7), so keep the release year with every forecast.

## Gaps

- **Tariffs:** Germany 2022 (operators had separate sheets) and the final 2024 sheet; TenneT 2022 (table is an image in the PDF); one large German distribution operator (Westnetz and Avacon refused this client); Belgium not opened; Poland's transmission tariff file not found; Sweden's price lists 2022 to 2026 not found; Italy 2027; France before August 2026; Spain's final 2026 and 2027 tolls and all system charges ("cargos"); Great Britain's zonal table for 2026/27 (an image) and years before 2026/27.
- **Taxes on power use:** only German levies were read. Electricity tax in Germany is from search. Dutch energy tax, French excise, the British climate change levy, Italian, Spanish, Polish, Swedish and Danish taxes were not reached.
- **Grid codes:** the German rules are paid, so only edition and dates can be stored. No change for demand was found for France, Italy, Great Britain; Denmark's 2026 changes were not opened. Status of RfG 2.0 after August 2026 not found.
- **Reliability:** CEER has nothing after 2018 that I could find, and no Netherlands row. Fifteen country rows have blank years whose position the PDF text does not show. Years 2019 on must come from each regulator; only Germany and the Netherlands (2024) were taken. Interruptions at 110 kV and above are reported by Great Britain only.
- **Policy:** national targets were not read (the German and Dutch law sites refused today). The transport targets of the renewables directive lay beyond the part of the page read. Hydrogen quota transposition by country not checked.

## Limits and risks

- Not a second pass: values were read once in the downloaded text, except the German 2025 to 2027 sheets and the TenneT tables, which I read twice.
- The Spanish unit tolls are from the hearing version of the 2026 memo, marked "draft"; the gazette may differ.
- CEER extraction is by script. Rows with fewer than nine numbers were dropped, not guessed. One oddity is kept as printed: France's low-voltage row equals its all-voltage row from 2011.
- Search-only rows are named as such in the "what changed" column and should not enter the library before someone opens the source.
