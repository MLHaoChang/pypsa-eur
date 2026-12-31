# Green ammonia hub (eh_ammonia_staged): Expert reader, part 1

Read: `project_templates/eh_ammonia.py` (all values and its ledger), `eh_staged_hubs.py`, `models/process_unit.py`, text search of `backend/`. Nothing was run. Code read on current master (wt-master, 01dbd662b0, 31 Dec); the template files are unchanged against the 24 Dec copy apart from measured notes.
Engine column: **yes** = the plan reads it; **check** = only the operational check after the plan; **shown** = stored and displayed; **no** = not in the template and not found by text search (not proven absent).
The power-system rows of `hydrogen-expert.md` (grid, wind, PV, battery, tariff, CO2, money) apply here too; only what differs is listed.

## 1. Parameters I expect, by their usual name

| Usual name | Section I open first | Today's default | Engine |
|---|---|---|---|
| Ammonia delivery (t/day), contract or upper limit, by year | Demand and growth | 50 / 100 / 150 t/day in 2027 / 2030 / 2035, continuous, synthetic | yes |
| Delivery lots (ship, rail, truck; tonnes and interval) | Demand and growth | continuous; field delivery_interval_h exists, not set | yes if set |
| Synthesis loop capacity (t/day) | Network > synthesis > Technical | 160 t/day fixed, 8.52 MW_el, in service from the first year; cannot be sized | yes |
| Minimum load (turndown) | Technical | 40 % (ledger: literature 20 to 70 %, swept) | yes (relaxed in the plan, exact in the check) |
| Minimum run time / minimum down time | Technical | 24 h / 8 h; down time stands for a warm restart | yes, as above |
| Ramp rate | Technical | 20 % of capacity per hour, "demo" | yes |
| Restart cost, cold-start time, hot-standby power (hold the catalyst warm) | Technical / Cost | start and stop cost 0 (loss counted as missed tonnes); cold start and standby: none | cost yes (0); rest no |
| Specific electricity (MWh/t), loop and compressors | Technical | 1.278 MWh/t (0.2473 MWh per MWh of NH3), sourced technology-data v0.14.0 | yes |
| Hydrogen per tonne | Technical | 5.93 MWh H2/t (about 178 kg at 33.33 kWh/kg, my conversion) | yes |
| Air separation unit: power, minimum load, nitrogen buffer | Network > air separation | not a unit; its 0.33 MWh/t is left out (ledger: +26 % on loop electricity) | no |
| Loop pressure, steam and waste heat from synthesis | Technical | none; pressure and temperature fields are shown only | shown |
| Synthesis forced outage rate, repair time; planned turnaround, catalyst change | Failures / Failures and service | none set on the loop (electrolyser: 4 %, 48 h) | no for this unit |
| Criticality for load shedding | Technical | loop "process critical", electrolysers "process flexible" | yes |
| Hydrogen buffer: size, pressure, min fill | Network > store | none existing; candidate 0 to 10,000 MWh, 60.05 EUR/kWh, 30 y | yes |
| Ammonia tank: size (t), boil-off, refrigeration power | Network > store | existing 50 t (assumed); candidate up to 6,000 MWh (about 1,160 t), 211.83 EUR/MWh, 20 y; boil-off none | size yes; boil-off no |
| Electrolyser | Network > electrolyser | existing 30 MW + candidates per stage; 0.68; no minimum load | yes |
| Wind and PV existing | Network > generator | 210 MW wind, 140 MW PV (1.75 x the hydrogen hub's, synthetic, cost 0) | yes |
| Other electric load on the site | Demand and growth | 40 MW, flat with noise | yes |
| Grey ammonia purchase price | Prices and contracts | 97 EUR/MWh (about 501 EUR/t), a model default, not a quote | yes |
| CO2 on the grey purchase | CO2 | 2.0 t CO2/t (synthetic); purchase then 128 EUR/MWh in 2027, 143 from 2030 | yes |
| Penalty for tonnes not delivered | Goals (with the delivery goal) | 800 EUR/t, synthetic, must stay above the purchase price | yes |
| Product value | Prices and contracts | 97 EUR/MWh (the purchase it replaces) | yes |
| Delivery goal: share of the contracted year, make-up period | Goals | 99 % of the contracted year (app default, assumed); make-up within 720 h; the tank may bridge an outage; product unit "MWh" | yes |
| Unit commitment method | Studies and Calculate > settings | linearised in the plan, then one exact check per stage; gap reported | yes |
| Hours calculated; storage across weeks | Years and hours | one representative week; tanks return to their start level within it | yes |

## 2. Jobs (first-click test)

1. Set loop turndown to 30 % and minimum down time to 48 h and see tank size and bought tonnes change.
2. Add the air separation unit with its own minimum load and nitrogen buffer.
3. Replace the continuous delivery by a ship of X t every N days.
4. Enter a three-week turnaround in one chosen year and see the tonnes missed and what covers them.
5. Fix the hydrogen buffer at the size my permit allows (t of hydrogen) and re-run.
6. Set the grey ammonia price as a yearly series and the penalty as a contract clause (cap, cover).
7. See the exact (binary) check for 2030 beside the plan and open the hours that differ.
8. Change the ammonia tank from t to m3 or back, and add boil-off.
9. Make the loop a size to be chosen between two fixed sizes (160 or 320 t/day).
10. Table of all process units with turndown, run times, ramp, specific energy: edit in one go.

## 3. Results I expect, in depth

- Levelised cost of ammonia (EUR/t) per stage, split: electricity, hydrogen step, synthesis, tanks, purchase, penalty.
- Loop: running hours, number and length of stops, load bands, tonnes per day against the contract.
- Tonnes delivered green / bought grey / not delivered, per stage, with the hours and cause.
- Both tank levels over time; the hour of lowest level; days of cover.
- Gap between plan and exact check per stage in EUR and in tonnes, always beside the cost figure (ledger: 2030 gap 3.49 M EUR a year against 0.9 M running cost).
- Electrical side of every unit in the load flow: compressor motors, rectifiers, reactive power at the connection.

## 4. What fails for me today (content, not drawing)

- One thing, two homes: the grey price is the purchase unit's cost and the money case's "reference purchase"; the penalty is a unit's cost and a product value on the busbar. I need one field each.
- Tanks in MWh of ammonia or hydrogen. I size in tonnes and days of cover. Show t first, MWh in brackets.
- The loop is fixed, sunk and has no failure data; a result "goal met" then says nothing about the loop itself. This must stand beside the verdict.
- One week with tanks that return to their start level cannot show a calm fortnight or a seasonal low. The limit is in the ledger only; it belongs beside tank sizes.
- Air separation left out lowers the electricity need: say it at the specific-energy value, with the size of the gap.
- 2027: the delivery (50 t/day) is below the loop's minimum output (64 t/day, my sum of 160 x 0.4); the loop must cycle. An expert wants this as a message, not to find it.
- Words: synthesis loop, turndown, hot standby, turnaround, air separation, days of cover. Not "Haber-Bosch link", "p_min_pu", "__buy_nh3".
