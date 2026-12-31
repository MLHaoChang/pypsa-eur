# Industrial plant (new; example chemical area of Antwerp): Expert reader, part 1

Read: `spec.md` (PORT-TEMPLATE-2, NEW-TEMPLATES-1, NEW-PLACES-1, CARRIER-FLEX-1), `models/process_unit.py`, text search of `backend/`. The template is not built: there is no code and no default, so every default below is "none yet". Nothing was run. Code searched on current master (wt-master, 01dbd662b0, 31 Dec).
Engine column: **yes** = a part for it exists in the calculation today; **shape** = only an hourly shape exists; **shown** = stored and displayed, not calculated; **no** = not found by text search (not proven absent). I give no figures of my own: where the trade has a rule, I name it.

## 1. Parameters I expect, by their usual name

| Usual name | Section I open first | Today's default | Engine |
|---|---|---|---|
| Grid connection: agreed power, voltage, Sk'' min / max, X/R | Network > grid connection | none yet | yes |
| Belgian day-ahead prices, grid fees, grid-code rule set | Prices and contracts; Site and grid rules | none: German prices today | yes once data exists |
| Electric load: peak, shape, shifts, growth by production line | Demand and growth | none yet; "industrial" shape exists | yes |
| Process heat demand per level: t/h of steam at each pressure, hot water, direct heat (deg C) | Demand and growth > heat | none yet; `services/process_heat.py` has a heat demand table per level (level, MW, shape) and a two-level demo with demo values | yes: one busbar per level; the plan counts MWh, the input check compares levels |
| Steam headers (high, medium, low pressure), let-down between them, condensate return | Network > heat busbars | none yet; labels LP / MP / HP are display classes with demo edges | several busbars and links: yes; let-down and condensate physics: no |
| Gas boiler: capacity, efficiency, minimum load, start time, failures | Network > boiler > Technical / Failures | none yet | yes (gas and electric unit in parallel on one level exist as "hybrid supply", gas unit with commitment) |
| Electric boiler: MW, voltage, response time | Network > boiler | none yet | yes |
| Heat pump: COP against source and sink temperature, highest supply temperature | Network > heat pump | none yet; COP from temperature exists (B32) | COP yes; reach (max_supply_temp_c): the input check stops a unit feeding a level above its reach |
| Combined heat and power: electric and heat output, power-to-heat ratio, minimum load, start cost, backpressure or extraction | Network > CHP > Technical | none yet | yes as a unit with heat port; extraction map: unknown |
| Heat store or steam accumulator: MWh, losses, level it serves | Network > store | none yet | yes (store, standing loss); level checked as above |
| Waste heat sources: MW, temperature, hours available | Network > heat source | none yet | yes as a source; level checked as above |
| Cooling demand and chillers | Demand and growth; Network | none yet; a detailed cooling plant exists for the data centre only | partly |
| Large motors: kW, start method, start current; ride-through; restart sequence | Network > unit > Technical (electrical) | fields exist (motor_kw, start_method, i_start_pu, ride_through_curve, restart_time_h) | screen |
| Drives and rectifiers: harmonic spectrum; power factor and capacitor banks | Technical limits | fields exist | screen |
| Gas price, gas grid capacity, CO2 price (EU ETS), free allocation | Prices and contracts; CO2 | none yet | gas and CO2 price yes; free allocation: unknown |
| Two goals: electricity and heat each with their own (spec) | Goals | none yet | yes in the multi-energy report; goal per type: to confirm |
| Cost of a production stop: EUR per hour, restart hours after a trip | Goals | none yet | lost-production value yes; restart time screen |
| Planned shutdown (turnaround) by year | Failures and service | none yet | maintenance windows exist |
| Demand response: which load may shift, for how long, at what cost | Demand and growth | none yet (D38, E16 exist) | yes |
| Hydrogen as fuel or feedstock, CO2 captured, heat or power sold | "Add an energy type or product" | none yet | carriers exist |

## 2. Jobs (first-click test)

1. Enter steam demand as t/h at three pressures from my balance sheet, not as MW.
2. Add an electric boiler beside the gas boilers and see when each runs by price.
3. Give the heat pump a top supply temperature and check it is refused on the high-pressure header.
4. Set the CHP's minimum load and start cost and read its starts per year.
5. Lose the largest boiler in the coldest week: heat not served by level.
6. Start the largest compressor motor direct on line and read the dip at the plant busbar.
7. Put a CO2 limit per year and see which boiler is replaced when.
8. Enter the cost of an unplanned stop of line 2 and the hours to restart.
9. Size a steam accumulator against the demand charge.
10. Table: all heat units with efficiency, minimum load, fuel, CO2 factor; edit in one go.

## 3. Results I expect, in depth

- Heat balance per level and hour: which unit served it, let-down, vented or wasted heat; the same for electricity.
- Heat and electricity not served, each against its own goal, with the outage that caused it.
- Fuel and CO2 per year by unit; cost of heat (EUR/MWh or EUR/t of steam) and of electricity, per stage.
- Running hours, starts and load bands of boilers, CHP and heat pump.
- Load flow with the electric boilers on; motor start, dip and restart table; harmonics and power factor at the connection.

## 4. What an expert of this industry will check first

- "Heat" as one number is wrong for a chemical site. Today the code keeps one busbar per level and the input check refuses a unit feeding a level above its reach, but the plan itself counts only MWh: no let-down, no condensate. Heat results must say so.
- Steam in t/h and bar, with MW in brackets.
- An electric boiler is a large step load: it belongs in the electrical checks as well as in the heat plan.
- After a dip the plant does not come back in an hour: restart time and its cost must reach the reliability result, not only a screen.
- Words: steam header, let-down, condensate, boiler, CHP, turnaround, production line. Not "halls", "berths", "racks".
