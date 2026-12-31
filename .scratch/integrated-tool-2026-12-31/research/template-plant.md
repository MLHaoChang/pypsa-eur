# Starting data: industrial plant with heat (task 70)

Place (NEW-PLACES-1): chemical area of Antwerp (Port of Antwerp-Bruges). Collected 31 December 2026.
Sure: **high** = read today in the source's own text or file; **middle** = secondary source or my own sum from sourced figures; **low** = search snippet only, or a stand-in. "assumed" = no source, reasoning given.
Money: as printed in each source; nothing converted.

## 1. Loads by kind and hour

| Load | Value | Low | High | Source, year | Sure |
|---|---|---|---|---|---|
| A real Antwerp steam and power supply | 220 t/h steam with 132 MW electricity (the same page also says 100 MW), gas turbines 2 × 43.6 MW, start 2005, over 80 M€ | | | [P1] INEOS / Essent plant | middle (page disagrees with itself) |
| Steam, template example | 40 MW heat, about 58 t/h | 10 | 100 | assumed: a quarter of the real plant above, to sit in the tool's 10–100 MW range; 0.69 MWh per t of steam assumed (10 bar, feed water 100 °C) | assumed |
| Electricity, template example | 15 MW | | | assumed | assumed |
| Steam pressure and temperature | 10 bar(g), 184 °C | | | [P2] uses this level for a methanol plant's steam; taken as a typical medium-pressure level | middle |
| Cooling | not found | | | – | – |

**Hourly shape (published profile, reproducible):** Hotmaps, heat demand of the chemical and petrochemical industry, 2018, one row per country and hour, 8,760 values that sum to 1,000,000 [P3]. For Belgium, computed from the file today: highest hour 1.050 × the mean, lowest 0.954 × the mean; daily swing about 3 % (night 1.02, midday 1.05 on 1 January). Scale the column `BE` so that its sum equals the plant's yearly heat.
- The profile is modelled from shift patterns and monthly output, not measured (the dataset's own README says so). It is by country (NUTS0), although the README's title says NUTS2.
- Electricity: no published profile found for a chemical plant; use the same shape (assumed).
- A planned stop (turnaround) is not in the profile: assumed 2 weeks every 4 years, entered as an outage of the load.

## 2. Growth to 2050

| Item | Value | Source | Sure |
|---|---|---|---|
| New production lines | +25 % heat and power in 2032, +25 % in 2040 | assumed; no public plan for a like plant | assumed |
| Share of heat that must be fossil-free | free input; no figure collected | – | – |
| Gas and allowance price path | not collected beyond 2025 actuals (section 5) | – | – |

## 3. Equipment there, and the grid connection

| Item | Value | Low | High | Source | Sure |
|---|---|---|---|---|---|
| Existing gas steam boilers | efficiency 0.94 (year average 0.939), forced outage 1 %, planned 0.5 weeks/yr, life 25 yr, unit 5 MW (0.5–50) | 0.92 | 0.95 | [P4] sheet 6.1 | high |
| Grid operator | Elia (transmission); Fluvius below 30 kV | – | | – | – |
| Elia fee 2026, monthly peak | 0.4525 €/kW/month (380–110 kV); 0.6765 (70–30 kV) | | | Elia tariff sheet 2024–2027, search snippet; Elia's site refused the file today (403) | low |
| Elia fee 2026, yearly peak | 11.0243 €/kW/yr (380–110 kV); 16.3701 (70–30 kV) | | | same | low |
| Elia energy fees (€/MWh), federal levies | not found | | | – | – |
| Tariffs from 2028 | not set (method for 2028–2031 under agreement) | | | snippet | low |
| Grid outages, Belgium | Elia's own figure not found; Fluvius states about 20 min/yr per Flemish customer, transmission included | | | snippet | low |
| Template default (0.2 % out, 17.5 h/yr) | no Belgian source supports or rejects it | | | – | assumed |

## 4. Equipment that may be built

Solar, wind, battery and combined heat and power: take from the library; not collected again. A heat store for steam is not in the catalogue below: not found.

| Item | 2025 | 2030 | 2050 | Low–high (2025) | Source | Sure |
|---|---|---|---|---|---|---|
| Electric steam boiler, 10 kV, 15 MW unit (5–60): cost | 0.11 M€/MW | 0.10 | 0.10 | – | [P4] sheet 5.1b | high |
| – fixed cost | 1,298 €/MW/yr | 1,237 | 1,116 | – | same | high |
| – variable cost | 0.61 €/MWh | 0.58 | 0.52 | – | same | high |
| – efficiency; forced outage; planned; life | 0.99; 1 %; 0.2 weeks/yr; 25 yr | | | 0.98–0.99; 0.5–1 %; 20–25 yr | same | high |
| Electric steam boiler, low voltage, 2 MW unit (1–5) | 0.25 M€/MW | 0.22 | 0.22 | +0.064 M€/MW for 12–16 bar | [P4] sheet 5.1a | high |
| Heat pump up to 150 °C: cost | 1.55 M€/MW | 1.50 | 1.35 | 1.25–1.80 (2050: 1.10–1.65) | [P4] sheet 2.b | high |
| – heat out per electricity in, at the sheet's stated lift | 2.75 | 2.85 | 3.00 | 2.25–4.0 | same | high |
| – when it makes steam | 0.15 lower; +0.20 M€/MW | 0.10; +0.15 | 0.05; +0.10 | – | same | high |
| – fixed; variable cost (sheet says "from last update in 2019") | 2,494 €/MW/yr; 3.6 €/MWh | 2,456; 3.54 | 2,345; 3.39 | – | same | high, old |
| – lowest load; life; planned stop | 25 %; 20 yr; 0.5 weeks/yr | | | 10–50 %; 15–30 yr | same | high |
| Gas boiler, new: cost; fixed; variable | 0.09 M€/MW; 2,000 €/MW/yr; 1.23 €/MWh | same | same | – | [P4] sheet 6.1 | high |
| Indirect cost on top (both boiler and heat pump sheets) | 0.23 M€/MW | | | – | [P4] | high |

Notes: the catalogue is the January 2026 data sheet; its text speaks of 2025 price level, but I did not confirm that every sheet is in 2025 money. The heat pump's lift: the sheet's row label is cut ("Based on a temperature lift of…"); the Notes page gives 100 K for the listed alternative rows. Read the full label before use, since the efficiency moves from 2.05 to 4.45 with the lift.

## 5. Prices and contracts

| Item | Value | Low | High | Source | Sure |
|---|---|---|---|---|---|
| Belgian day-ahead, 2025 average | 82.5 €/MWh (70.9 in 2024) | 82.5 | 83.3 | [P5]; 83.3 on euenergy.live (snippet); +18 % in [P6] | middle |
| Hours below zero, 2025 | 519 (404 in 2024) | | | [P5] | middle |
| Hourly series | ENTSO-E transparency platform, zone BE; not fetched (the energy-charts API timed out today) | | | – | not done |
| Gas, TTF, 2025 average | 36 €/MWh (34 in 2024) | | | [P6] | high |
| EU allowance, 2025 average | 73–74 €/t (61–86 within the year; 81 in the last quarter) | 61 | 86 | [P6]; [P7] | high |
| CO2 of natural gas | 0.202 t per MWh (56.1 kg/GJ, lower heating value) | | | standard IPCC value; not opened today | middle |
| Gas grid fees, Belgian energy taxes | not found | | | – | – |
| Bought steam from a network | price not found. ECLUSE (left bank) supplies steam from waste incineration to chemical plants since 2019; Evonik joined in Dec 2026 | | | snippets | low |

What these mean together (my sums, middle): steam from the gas boiler costs (36 + 0.202 × 73.5) / 0.94 = **54 €/MWh of heat** before gas grid fees. The electric boiler beats that when power, with its energy fees, is below about 53 €/MWh; the heat pump making steam (2.6) when power is below about 140 €/MWh, before its capital cost. At the 2025 average of 82.5 €/MWh the electric boiler runs only in cheap hours, so the result of this template hangs on the hourly prices and on the peak fees of section 3.

## 6. Outages, goal, CO2

- Outage data of the heat units: in section 4 (forced outage 1 % for both boilers; the heat pump sheet gives 0 forced-outage days, which is optimistic and should be marked).
- Goal: electricity and heat each with their own goal (spec). No public figure for a tolerable loss of steam was found; assumed 99.9 % for both to start, to be replaced by the plant's own.
- Grid CO2, Belgium 2025: 181.7 g/kWh as consumed ([P5], method not stated on the page; middle).
- CO2 of the starting plant (my sum): 40 MW × 8,760 h / 0.94 × 0.202 = about 75,000 t/yr, or 5.5 M€/yr at 73.5 €/t.

## 7. The place

- NextGen District, Port of Antwerp-Bruges: a development zone next to the large chemical plants; the port's page [P8] names a 14-hectare plot (PureCycle) and other settlers, and gives no list of free plots. The 88 hectares often quoted come from other pages (snippets).
- Heat network Antwerp North: waste heat from Indaver to Boortmalt, first phase February 2024, 80,000 t CO2/yr less when complete [P9] (no MW given).

## 8. Not done, and the risk

- Free plot on a satellite view, and the picture: not done.
- Elia's tariff file and outage record could not be opened; the fee values are from a snippet and must be read in the file before use.
- Belgian grid-code rules for a large load, gas grid fees and energy taxes: not collected.
- Loads are assumed sizes on a modelled shape; the only real anchor is one 2005 plant.
- No cost or loss figure for steam storage; no cooling figure.

## Sources
- [P1] Power Technology, INEOS Antwerp CHP: https://www.power-technology.com/projects/antwerp/
- [P2] Danish Energy Agency, Technology Data – Renewable fuels, ch. 5.2: https://ens.dk/media/7824/download
- [P3] Hotmaps, load profile industry chemicals and petrochemicals 2018, DOI 10.5281/zenodo.4687203: https://gitlab.com/hotmaps/load_profile/load_profile_industry_chemicals_and_petrochemicals_yearlong_2018
- [P4] Danish Energy Agency, data sheet for industrial process heat, updated January 2026: https://ens.dk/media/7758/download (catalogue text, April 2026: https://ens.dk/media/8517/download)
- [P5] Electricity Maps, grid review 2025, Belgium: https://www.electricitymaps.com/grid-in-review-2025/belgium
- [P6] European Commission, Quarterly report on European electricity markets, Q4 2025: https://webgate.ec.europa.eu/circabc-ewpp/d/d/workspace/SpacesStore/3fffc5f5-bdc8-45e2-bee3-1f872e9921d0/download
- [P7] ESMA, Carbon markets report 2026: https://www.esma.europa.eu/sites/default/files/2026-07/ESMA50-481369926-34622_Carbon_markets_report_2026.pdf
- [P8] Port of Antwerp-Bruges, NextGen District: https://portofantwerpbruges.com/en/business/industry/nextgen-district
- [P9] World Ports Sustainability Program, Antwerp North heat network: https://sustainableworldports.org/project/port-of-antwerp-bruges-antwerp-north-heat-network-reusing-residual-heat/
- Elia tariff sheet (not opened, 403): https://www.elia.be/-/media/project/elia/elia-site/customers/tarrifs-and-invoicing/20231220_tarifs-pour-acces-au-reseau-2024-2027_en.pdf
