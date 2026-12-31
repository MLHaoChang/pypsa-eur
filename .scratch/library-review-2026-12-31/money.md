# Library review, group `money` (31 December 2026)

Tariffs, contracts, prices, finance and load shapes. 85 rows in `money.tsv`:
35 fine, 22 missing, 14 outdated, 7 two values, 6 unmarked, 1 wrong.
Of the 35 "fine", 21 are invented or assumed values that say so in the file. They are fine as labels, not as numbers.

## The ten findings that matter most

1. **Dutch tariffs end today; the 2027 ones are published and not in the library.**
   All three Dutch items have `valid_to` 2026-12-31, and no template year (2027 on) is covered.
   - TenneT 110/150 kV: contracted kW 65.62 → 79.66 EUR/kW/year, weighted peak 7.77 → 9.24 EUR/kW/month.
   - TenneT 220/380 kV: 49.28 → 57.03 and 6.17 → 4.44. Fixed charges unchanged.
   - Liander 1-20 kV: kWh 0.0226 → 0.0344, monthly peak 3.57 → 4.55, contracted kW 27.48 → 27.72.
   - Effect: a flat 50 MW site at 110/150 kV pays about 7.9 M EUR in 2026 and 9.5 M EUR in 2027 (+20 %). A 2 MW, 8 GWh Liander site goes from 322 k to 440 k EUR (+37 %).
   - The 2026 values in the library are right: both source files have the hashes the library records.

2. **The Dutch items cover little of a 10 to 100 MW site's bill.**
   - The TenneT items bill the contracted kW only. The weighted monthly peak is stored and not billed (known, LG-08). On a flat load it is 59 % of the 110/150 kV bill.
   - The only Liander item stops at 2 MW. The class above it (transformer HS+TS/MS) is missing: 2,760 EUR + 47.88 EUR/kW/year + 6.24 EUR/kW/month in 2026, and 55.56 and 9.71 in 2027. A 10 MW site: 1.23 M EUR in 2026, 1.72 M EUR in 2027.
   - The tariff for at most 600 hours a year (backup connections) is missing too.

3. **The gas price is one number for 2027 to 2045: 67.65 EUR/MWh.**
   It was back-calculated from an older template figure, and the file says so.
   Statnett's market analysis of October 2026 has European gas at about 75 EUR/MWh now and 15 to 35 from 2035.
   On the template's heating-value basis that is about 83 now and 28 (17 to 39) from 2035.
   - Effect: a gas engine runs at 149 EUR/MWh of electricity in every year. From 2035 the published range gives about 66 (43 to 89) before CO2.

4. **No CO2 price on the site's own gas and diesel units.**
   The data centre, own site and microgrid count the tonnes and never price them. Only the hydrogen and ammonia hubs have a CO2 price.
   - Effect: at about 100 EUR/t (Statnett's central case; 70 in its low case) a gas engine at 48 % carries 42 EUR/MWh of electricity that the templates leave out.
   - Findings 3 and 4 pull in opposite directions: 66 + 42 = 108 against today's 149.

5. **The power price is a daily bell, the same every day and every year.**
   Mean 78.3 EUR/MWh for the data centre and own site, 68.1 for the hydrogen hub, both called German. It has no ledger row of its own.
   Statnett has the continental average at about 50 EUR/MWh from 2035 (35 to 80), with more hours near zero.
   - Effect: a 300 GWh/year data centre pays about 8.5 M EUR a year too much for energy from 2035.
   - With no cheap hours, a battery or a flexible electrolyser earns too little in the model.
   - The hybrid plant's "low" case (mean 60.6) is above that published central value.

6. **Four invented "German" network charges, and none has the real structure.**
   Data centre and own site: 35/20 EUR/MWh, energy only. Hydrogen hub: 25/15. Hybrid plant: 20. Pack default: 25.1 EUR/MWh plus 135.8 EUR/kW/year.
   The 2026 sheet of the four transmission operators: 53.06 EUR/kW/year + 0.69 ct/kWh at extra-high voltage, 76.70 + 0.43 at the transformer level (2,500 hours or more).
   - Effect: at 8,000 hours that is 13.5 to 13.9 EUR/MWh against the template's 27.5, about 3.3 M EUR a year on 240 GWh. Regional 110 kV sheets cost more and were not opened.
   - With no capacity charge, cutting the peak is worth nothing in the data centre and own-site templates.
   - Missing: the discount for steady loads (to 20 % of the charge at 7,000 hours), now being replaced; and 2027 (provisional average 3.54 ct/kWh after 2.86).

7. **The "grey" ammonia price cites a key that prices green imports.**
   97 EUR/MWh (501 EUR/t) is PyPSA-Eur's `imports.price.NH3`. The code that reads it is headed "Add green energy import options".
   The template calls it grey and adds grey ammonia's CO2 cost on top. This is the one row marked wrong.
   - Effect: the reference purchase and the product value of the ammonia case rest on a number that means something else. The H2Global result (811 to 1,000 EUR/t) is the published green price.

8. **Hydrogen prices are low against the regulators' report.**
   Delivered hydrogen for the data centre's fuel cell is 150 EUR/MWh (5 EUR/kg, assumed). ACER's 2025 report has renewable hydrogen at about 8 EUR/kg (7 to 10) to produce.
   - Effect: the fuel cell's fuel would cost 240 instead of 150 EUR/MWh. Sure: low (the ACER page gave an error today; read through search).
   - The Hydrogen Bank hint (0.37 to 0.48 EUR/kg) is the 2024 pilot. The May 2026 auction's general basket cleared at up to 0.98; sources give its low end as 0.44 or 0.57.

9. **One number, 7 %, on two bases; and money years that do not match.**
   - The pack's discount rate is 7 % real before tax (a PyPSA-Eur fill value). The templates' cost of capital is 7 % nominal after tax ("assumed, no primary source"), which is 4.9 % real at 2 % inflation.
   - Cost of equity is 7 % in five templates (equal to the cost of capital) and 9 % in the hybrid plant.
   - The hubs' CO2 path (80, then 120 EUR/t) is labelled 2020 money in a 2025-money case, so the case lifts it by five years of inflation.
   - Presets, templates, hybrid plant and ammonia are pinned to four pack versions.

10. **Load shapes: two, both synthetic, none for the coming templates.**
    Office and two-shift industry only (known, LG-14). Nothing for a data centre, a port, industry with heat or truck charging.
    - Effect: the data centre runs flat; a port or truck depot would have no shape to start from.

Also: the capacity-market hint of 20 to 60 GBP/kW/year is out of date. The 2026 auctions cleared at 5.00 (one year ahead) and 27.10 (four years ahead).

## What was checked, and how

- **Opened at the source, numbers read in the file:**
  ACM's TenneT decisions for 2026 and 2027; ACM's Liander workbooks for 2026 and 2027; the 50Hertz 2026 price sheet; Eurostat's price index (the 1.2573 factor recomputed); Statnett's market analysis 2026-60; Ofgem's capacity market report 2025/26; the pv magazine page behind the PPA range.
- **Checked inside the repository:**
  the hybrid plant's five price series (means and negative hours recomputed), the two load shapes, the German tax pack, every template's finance block, the PyPSA-Eur key behind the ammonia price.
- **Read through search results only, page not opened (marked "middle" or "low" in the table):**
  ACER hydrogen report, Hydrogen Bank third auction, H2Global, EirGrid auctions, Destatis trade-tax average, Energinet and Fingrid 2027, German 2027 provisional charges, the load-shape sources.
- **Second check of the top five:**
  the Dutch 2027 values match the percentage changes the decision itself states (+16 %, −28 %, +20 %) and Liander's own 2026 sheet; the German 2026 values match the earlier record in `.scratch/gridspine-library-eu/03-TARIFFS.md`; the Statnett passages were read in both the summary and the chapter; the missing CO2 price was confirmed by search of the template code.

## What was not checked, and why

- The German 2027 price sheet: netztransparenz.de answered 503 and 404. Only the average is known.
- France, Spain, Italy, Poland, Sweden: no tariff opened. The first three have sources listed in earlier work; Poland has none.
- Statnett's money year: not stated in the passages read. Treat its prices as real, about 2026.
- Sources cited inside the files and not reopened: dena PPA analysis, the Commission's quarterly report (link not openable), EEX, GOV.UK, Digital Realty, GPU list prices, the German depreciation table, the eight data-centre cost rows.
- Diesel price, value of lost load, grid CO2 per MWh, CO2 per tonne of grey ammonia: no source looked for.
- A sourced cost of capital by country and technology: not found in an openable source.
- Earlier pack versions: only 2026-12-25 was read. `tariffs.json` and `finance.yaml` are unchanged in content since 2026-10-26 by the file's own note.

## What to add to the library

1. **Dutch 2027 items today:** TenneT 110/150 and 220/380 kV, Liander 1-20 kV, plus the two Liander classes above 2 MW and the 600-hour tariffs. All values are in `money.tsv`.
2. **One real German tariff** from the transmission operators' sheet (2026 values in `money.tsv`; 2027 when the sheet opens), with the two branches by hours of use and the steady-load discount. Replace the four invented ones with it.
3. **A price file in the pack, by year 2027 to 2050, with low and high:** gas, CO2, wholesale power, hydrogen. Start from Statnett 2026-60; add the TYNDP 2026 scenarios once their price table is found.
4. **A CO2 price on the site's own fuel** in the data centre, own-site and microgrid templates.
5. **Finance defaults in the pack:** inflation, cost of capital with its basis, cost of equity, tax pack. One place, read by every template.
6. **Countries, in this order:** Germany (every template is German today), then Denmark (published 2027 values, open data), France (new tariff from 1 August 2026), Spain, Italy, Norway and Finland, Poland, Sweden. Tax packs are missing for all of them except Germany and the Netherlands.
7. **Load shapes:** data centre (training, inference, colocation), industry with heat by branch (Hotmaps), truck depot and public charging (Fraunhofer ISI), port. Each source needs its licence confirmed first.
8. **Refresh the hints:** capacity market, Hydrogen Bank, baseload PPA.
