# Hydrogen hub (eh_h2_hub, eh_h2_hub_staged): Expert reader, part 1

Read: `project_templates/eh_templates.py` (build_eh_h2_hub), `eh_staged_hubs.py`, `models/process_unit.py`, text search of `backend/`. Nothing was run. Code read on current master (wt-master, 01dbd662b0, 31 Dec); the template files are unchanged against the 24 Dec copy apart from measured notes.
Engine column: **yes** = the plan reads it; **screen** = only a minutes-scale check reads it; **shown** = stored and displayed, not calculated; **no** = not in the template and not found by text search (not proven absent). "1y" = single-year template, "st" = staged.

## 1. Parameters I expect, by their usual name

| Usual name (PLEXOS / HOMER / PowerFactory word) | Section I open first | Today's default | Engine |
|---|---|---|---|
| Grid connection: agreed import (MW) | Network > grid connection > Technical | 200 MW; loss 0.5 % (1y), 0 (st) | yes |
| Export limit, feed-in price | Network > grid connection; Prices | none: no export unit in this template (only the hybrid plant has one) | no here |
| Short-circuit power Sk'' max / min, X/R at PoC | Network > external grid > Technical | 5,000 MVA at 220 kV, 900 MVA at the 110 kV hub; one value, no min/max; X/R none | screen |
| Grid outage rate and repair time | Network > grid connection > Failures | out 0.2 % of time, 12 h repair, "assumed, no source" | yes |
| Wind, PV existing (MW), hourly profile | Network > generator; Time series | wind 120, PV 80, synthetic week | yes |
| Wind, PV, battery candidates: max size, capex, FOM, life | Network > unit > Cost / Years | 1y: wind 300, PV 150, battery 200 MW x 6 h; st: 150 / 80 / 80 MW x 4 h per stage; pack prices | yes |
| Battery round-trip efficiency, min SoC, C-rate, calendar and cycle ageing | Network > battery > Technical | 0.95 in, 0.95 out; cell wear by use is counted in the sizing (`solver/battery_wear.py`, generic LFP curve) | yes; whether wear is on for this template: not checked |
| Electrolyser rated power (MW_el) | Network > electrolyser > Technical | 60 MW (1y), 30 MW existing + up to 40 MW per stage (st) | yes |
| Electrolyser type (alkaline, PEM, SOEC) | Network > electrolyser > General | not stated; price row "electrolysis" | no |
| Efficiency (kWh/kg, LHV or HHV stated) | Technical | 0.68, flat; basis not written on the value (pack alkaline: 0.6217) | yes |
| Part-load efficiency curve | Technical | none; the series generator refuses "part_load" | no |
| Minimum load, standby power, hot / cold start time and energy | Technical | none (runs from 0, free start) | no (the fields exist for process units: p_min_pu, min up / down) |
| Ramp rate | Technical | none | no |
| Stack degradation (% per 1,000 h), stack life, stack replacement cost | Cost / Years | none; library says "stack replacement cost: not established" | no |
| Electrolyser forced outage rate, repair time | Failures | 4 %, 48 h | yes |
| Rectifier: pulse number, harmonic spectrum, power factor, rated MVA | Technical (electrical) | fields exist (harmonic_source incl. "thyristor-stack"; load_pf on loads); none set | screen, reads "unknown" |
| Compressor power (kWh/kg), suction / delivery pressure | Network > compressor | no compressor unit; tank price "including compressor" | no |
| Hydrogen storage: capacity (t or MWh), pressure, min fill, losses | Network > store > Technical | 2,000 MWh, cyclic over the week; pressure field shown only | capacity yes; pressure shown |
| Fuel cell: size, efficiency, failures | Network > fuel cell | 10 to 80 MW, 0.50, 5 %, 36 h | yes |
| Hydrogen demand (t/day or kg/h), profile, delivery lots (trailer, pipeline) | Demand and growth | 25 MW of H2 flat (1y); 10 / 18 / 25 MW in 2027 / 2030 / 2035 (st); in MW (LHV), not t/day | yes; lots: field delivery_interval_h exists, not set |
| Electric process load | Demand and growth | 40 MW with small noise, critical | yes |
| Water use and price, oxygen and waste heat sold | Demand and growth > products | none; an "oxygen co-produced" line exists in the business case code | no in the plan |
| Wholesale price series | Time series > prices | synthetic: 60 EUR/MWh plus an evening peak up to 95 | yes |
| Network tariff, demand charge, power factor charge | Prices and contracts | 25 EUR/MWh 08-20 h, 15 otherwise, synthetic; no demand charge | yes |
| Grey hydrogen price, energy content, CO2 intensity | Prices and contracts | 2.0 EUR/kg, 33.33 kWh/kg, 10 kg CO2/kg, synthetic | yes (money case) |
| CO2 price path | CO2 | 80 EUR/t from 2027, 120 from 2030 (money of 2020) | yes |
| Renewable-hydrogen rules (hourly matching, new plant, same zone) | CO2 or Goals | a carbon-free share with "hourly matched" exists; no rule set of that law | partly |
| Hydrogen delivery goal, make-up period | Goals | 99 % of the contracted year (app default, assumed); late amounts may be made up within 720 h; the tank may bridge an outage; product unit "MWh" | yes (reliability of the product) |
| Cost of energy not supplied (VoLL), penalty for hydrogen not delivered | Goals | 5,000 EUR/MWh; hydrogen penalty: none (grey purchase only in the money case) | VoLL yes |
| Islanding: bridge time, sustained time, grid-forming share | Technical limits | bridge 600 s, sustained 1 h, batteries form the island; island rows off | screen (plan only if switched on) |
| Stress case | Failures and service | low-wind week, once a year, renewables x 0.35 | yes |
| Discount rate, inflation, money year, life of case | Money | 7 %, 2 %, 2025, to 2045 | yes |
| Hours calculated | Years and hours | one representative week (168 h) per stage | yes |

## 2. Jobs (first-click test), by the trade's words

1. Set electrolyser minimum stable load to my maker's figure and see the hours below it.
2. Paste a part-load efficiency curve (load %, kWh/kg) for all stacks at once.
3. Enter stack replacement after N operating hours and see it in the cash flow.
4. Change the hydrogen demand from flat to tube-trailer lots on weekdays, in kg.
5. Give Sk'' min and max and X/R of the 220 kV connection from the operator's letter.
6. Set the rectifier to 12-pulse with my spectrum and read THD at the PoC.
7. Add a compressor between electrolyser and tank with its kWh/kg.
8. Switch the plan to "must ride through a 4 h grid loss" and see what it adds.
9. Run only 2030 on the design as built, with electrolyser 2 out for a week.
10. Export hourly electrolyser load, tank level and grid import for one stage as a table.

## 3. Results I expect, in depth

- Levelised cost of hydrogen (EUR/kg) per stage, broken into electricity (own, grid), tariff, capex, upkeep, stack, storage; against the grey price plus CO2.
- Electrolyser: full-load hours, load duration curve, starts, hours per load band, energy per kg actually reached.
- Tank: level over time, lowest level, hours empty; hydrogen not delivered (t, hours, share) with the causing outage.
- Hourly balance for electricity and hydrogen side by side; curtailed wind and PV; share of grid power in each kg.
- Grid: loading of connection and transformers, voltages, N-1, short-circuit levels against switchgear, harmonics, reactive power at the PoC against the code.
- Which value the engine really used (0.68 or the pack's 0.6217) beside every result that depends on it.

## 4. What fails for me today (content, not drawing)

- Hydrogen in MW and MWh (LHV; the product's unit in `SITE_PRODUCTS` is "MWh") with no kg/h or t/day beside it; the basis (LHV or HHV) is not on the efficiency. Spec CARRIER-FLEX-1 promises t/day.
- An electrolyser with no minimum load, no start behaviour, no part-load curve and no wear is a lossy cable to me. Each missing one needs a line "not modelled", so I don't hunt for it.
- Efficiency 0.68 differs from the priced technology's 0.6217: one unit, two values.
- The single-year hub has 60 MW electrolyser, the staged one 30 MW: after the merge one default must remain.
- Grey hydrogen is a money-case comparison only: in the plan the offtake must be met, with no purchase and no penalty. Say so where the demand is entered.
- Words to use: electrolyser, stack, rectifier, minimum load, specific energy (kWh/kg), full-load hours, levelised cost of hydrogen. Not "link", "bus1", "p_nom" as first name.
