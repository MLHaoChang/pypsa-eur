# Library review: technology values (31 December 2026)

Scope: `defaults_pack/versions/2026-12-25/values.csv` (the pack in force), the three regional packs dated 2026-12-20, `reference_data/`, and the technology numbers typed in `project_templates/*.py` and their `solver_config.json` / `eh_template.json`. Rows are in `technology.tsv` (54 rows).

How the pack in force is chosen: `loader.load_defaults_pack(None)` takes the last name of the sorted EU directories, so 2026-12-25; a regional pack only when `region=` is passed, then the newest date for that region (2026-12-20). The templates do not use "newest": `eh_templates.py:296` pins 2026-12-25, `eh_ipp.py:35` and `eh_ammonia.py:36` pin 2026-10-26. The rows those two use are the same in both versions.

Conversion used below: DEA 2020 EUR to 2025 EUR x 1.2562. This is technology-data v0.14.0's own factor, back-calculated from the hydrogen tank row (60.0469 / 47.8); its 2015-to-2025 factor is 1.3358.

## The ten findings that matter most

1. **One cost year for every build year (missing).** Every priced row is the 2030 projection and `pricing.price_from_pack` has no year argument. Staged and own-site templates add candidates with `build_year` 2027, 2030, 2035 and allow planning to 2060; all get the 2030 price. From the same source (technology-data v0.14.0, files for 2025 to 2050), relative to 2030: a 4 h battery is +32 % in 2025, -17 % in 2035, -35 % in 2040, -51 % in 2050; ground PV +23 %, -16 % (2040), -24 % (2050); electrolysis +20 %, -20 %, -33 %; hydrogen tank +13 %, -40 %, -53 %; ammonia loop +11 %, -18 %; onshore wind +4 %, -6 %. So a 2040 stage overpays for storage by about a third and a 2027 stage underpays by about a fifth. For 2040 today the user gets the 2030 number with no warning.
2. **Battery upkeep is about 14 times too low (outdated).** The pack books 0.3375 % of the inverter cost, 0.72 EUR/kW a year. The current DEA battery sheet (amended May 2025) gives 8.091 kEUR2020/MW a year for 2030, about 10.2 EUR/kW in 2025 EUR, 1 % of a 4 h system's cost a year (range 6.7 to 12.9). Effect: roughly +10 % on a battery's yearly cost in every template.
3. **Battery life and ageing are optimistic (outdated, partly known as LG-06).** Pack: cells 25 years, no ageing, and the templates set battery degradation to 0. Current DEA: 20 years for 2030 (15 for 2025; range 8 to 30) and 6000 cycles. A battery cycled daily reaches 6000 cycles in about 16 years. Effect: yearly cell cost about 10 to 25 % low.
4. **The DEA electrolyser reference carries the wrong money year (wrong).** `eu-dea-2026-08.json` and the lifecycle file label the ten AEC/PEM entries 2020 EUR; the workbook's Intro (same file hash as the repo's pin) says "Except the chapters on pyrolysis and electrolysis which are in 2025 EURO". Anyone who converts the reference to 2025 money adds about 26 % that is not there. The README repeats the error.
5. **Electrolyser cost has a factor-two spread and the pack shows none of it (unmarked).** Pack 1886 EUR/kW (2030, source "private communications; IEA", not openable). DEA AEC 100 MW: 1254 (2025), 990 (2030). European Hydrogen Observatory, projects in Europe, 2025: 2075 alkaline, 2196 PEM. The pack value is defensible as a central value; the range 990 to 2075 moves hydrogen cost by roughly +/-25 %. The pack's own range is a flat +/-30 %.
6. **Electrolyser efficiency typed as 0.68 in the hydrogen templates (two values).** Pack 0.6217, current DEA 0.612 (2030, LHV, stack and balance of plant, 54.5 kWh/kg). 0.68 is above DEA's upper bound for 2050. Effect: about 10 % too much hydrogen per MWh in h2 hub, staged h2 hub and ammonia.
7. **Onshore wind upkeep about 40 % low (missing).** The pack has the fixed share (16.8 EUR/kW a year) and no variable row, although technology-data has one (1.80 EUR/MWh). Current DEA: 20.9 EUR/kW a year fixed plus 2.48 EUR/MWh. Effect: wind cost of energy about 8 to 10 % low in hybrid plant, h2 hubs, ammonia. The same omission: diesel (8.0 EUR/MWh), high-temperature heat pump (4.05 EUR/MWh of heat, which is 20 times its fixed upkeep), electric boiler (1.11 EUR/MWh).
8. **Own-site PV is priced as half household roofs (wrong, partly known as K03).** `eh_site.py` uses `solar-rooftop` = 884 EUR/kW, which technology-data builds as "50% solar-rooftop commercial and 50% solar-rooftop residential". DEA commercial roof 647, ground PV 556 (2030, 2025 EUR, AC). Effect: PV on the own-site template 37 to 59 % too dear, so the plan builds less of it.
9. **Ground PV and wind are from an older DEA edition (outdated).** PV: pack 482 EUR/kW and 11.9 EUR/kW a year; current DEA 556 and 9.9. Wind: pack 1383; current 1440. Net effect small for wind (-4 %), about -10 % on PV cost. Also PV output loss: templates 0.5 % a year, DEA 0.25 %.
10. **Battery losses: four values, none sourced in the templates (two values).** Pack round trip 0.9216 (built from a mislabelled row: the source's 0.96 is the DC round trip, not one way); templates 0.9025, 0.8836 and 0.880. DEA AC round trip 0.91 (2025 to 2030). Effect: 1 to 4 % of cycled energy.

Smaller: three technologies sit in 2018, 2019 or 2020 money beside 2025 rows (supercapacitor, process heater, molten salt: 21 to 29 % low); regional packs price a gas turbine under `gas-genset` while the merged efficiency is now a gas engine's 0.48; 136 low/high pairs are a flat +/-30 % although the sources print their own bounds (it gives a diesel efficiency range of 24 to 46 %; DEA says 33 to 37 %).

## What was checked and how

- All 123 technology rows of my group in the pack in force (battery, PV, wind, gensets, turbines, fuel cells, electrolysis, ammonia, tanks, heat, supercapacitor, high-C battery). Campus equipment, `dc-arch-*`, `dc-business-case`, tariffs and finance were left to the other reviewers.
- 60 rows compared cell by cell with technology-data v0.14.0 `costs_2030.csv`, downloaded from the tagged URL the pack cites: all 60 match exactly. The same rows read for 2020 to 2050.
- DEA workbooks downloaded and opened: energy storage v0011 (hash equals the repo's pin), fuels v0015 (hash equals the pin), power and heat v0019 (hash equals the pin), and the v0017 PDF the gas-engine rows cite. Read: battery, hydrogen tank, molten salt, large tank store, gas engine plant, small gas engine, open-cycle and combined-cycle turbine, diesel, SOFC, PEM fuel cell, onshore wind, ground PV, tracker PV, commercial roof PV, air-source heat pump, electric boiler, gas boiler, AEC 100 MW, PEM 100 MW (from the repo's extract), ammonia, methanol.
- PNNL-28866 opened for the supercapacitor rows (Table ES.2: they hold).
- Market checks opened: European Hydrogen Observatory electrolyser cost file, BNEF storage cost survey 2026 page, Ember battery cost report.
- All ten template builders read for typed technology numbers; `presets.json` read (it holds chat-model providers, no technology value).
- Top five re-read at the source a second time (battery sheet rows 11, 18, 28; fuels Intro rows 6 and 7; wind rows 24 and 25; roof PV row 17; `pricing.py` and the `build_year` loops).

## What was not checked and why

- The regional sources (UK DESNZ, US EIA, Canada CER): not opened; only the meaning of the `gas-genset` row was compared. LG-18 covers them.
- The DEA industrial process heat workbook (heat pump 302.b, electric boiler 310.1, process heater 312.c): not re-opened; those rows were compared with technology-data only.
- Morgan 2013 (ammonia tank) and the 1.75 factor of the high-C battery: not opened.
- IEA Global Hydrogen Review pages returned 403 and NREL ATB was unreachable; no figure from them is used.
- Fuel prices typed in templates (gas 67.65 EUR/MWh, diesel 260 EUR/MWh of electricity, hydrogen 150 EUR/MWh): noted as unsourced, not reviewed (tariff and price reviewers).
- No template was re-solved; the effects above are arithmetic on cost shares, not model runs.
- The battery market figure for 2027 (about 190 EUR/kWh) is my own sum of two quoted figures in dollars, not a quoted number.

## What to add to the library

1. Rows per projection year (2025, 2030, 2035, 2040, 2045, 2050) for every priced technology, chosen by build year. The source files are already cited by the pack.
2. Battery from the current DEA sheet: total cost split (energy, power, other project cost), upkeep per MW, life by year, cycle life, AC round trip; a marked ageing assumption.
3. Variable upkeep rows: onshore wind, diesel, heat pump, electric boiler, molten salt.
4. Electrolyser: AEC and PEM as separate rows with DEA and Observatory as low and high; minimum load, ramp, start time, degradation per 1000 h, stack interval; correct money year in the reference files.
5. Hydrogen chain: tank charging loss, compressor, cavern, air separation unit, ammonia cracker, methanol synthesis.
6. Heat and cold: heat pump below 100 degC, gas boiler, hot-water tank store; chillers and cold stores (no open source found yet).
7. Charging and shore power: megawatt truck chargers, depot chargers, shore-power converters (no open source found yet).
8. PV variants: commercial roof, ground fixed, ground tracker; yearly output loss as a row. Small gas engine (1 to 10 MW). Offshore wind.
9. Source bounds in place of the flat +/-30 % wherever the source prints them.
10. One money year for all rows (index the 2018, 2019 and 2020 rows), and the README line that still says the pack is in 2020 EUR.

## Counts (54 table rows)

missing 20, outdated 9, fine 8, unmarked 7, two values 6, wrong 4.
