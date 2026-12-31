# Truck charging depot (new; example logistics area of Venlo): Expert reader, part 1

Read: `spec.md` (PORT-TEMPLATE-2, NEW-TEMPLATES-1, NEW-PLACES-1, CARRIER-FLEX-1), `models/process_unit.py`, text search of `backend/`. The template is not built: there is no code and no default, so every default below is "none yet". Nothing was run. Code searched on current master (wt-master, 01dbd662b0, 31 Dec).
Engine column: **yes** = a part for it exists in the calculation today; **shape** = only an hourly shape exists; **shown** = stored and displayed, not calculated; **no** = not found by text search (not proven absent). I give no figures of my own: where the trade has a rule, I name it.

## 1. Parameters I expect, by their usual name

| Usual name | Section I open first | Today's default | Engine |
|---|---|---|---|
| Grid connection: agreed power (the limit that shapes the site), voltage, Sk'', year it can grow, non-firm terms | Network > grid connection | none yet | yes (staged and non-firm connections exist) |
| Dutch day-ahead prices, grid fees incl. the peak-based charge, grid-code rule set | Prices and contracts; Site and grid rules | none: German prices today | energy and demand charge yes once data exists |
| Arrivals per hour by weekday; trucks based here or passing through | Demand and growth > charging | none yet | no (only a fixed "depot" night shape, 22 to 06 h, with a weekend factor) |
| Energy per stop (kWh) or arrival and target state of charge, battery kWh | Demand and growth > charging | none yet | no |
| Stay time (minutes or hours); latest departure | Demand and growth > charging | none yet | no |
| Chargers: number, kW each (CCS, megawatt charging MCS), shared power cabinets, efficiency | Network > charger > Technical | none yet | no charger unit found; a link with losses is possible |
| Truck charging curve (power against state of charge) | Network > charger or vehicle | none yet | no |
| Managed charging: may delay within the stay, priority rules | Demand and growth (flexibility) | none yet ("can be added" in spec) | demand response exists (D38); per-vehicle: no |
| Power back to the grid from parked trucks | "Add" | none yet | no |
| Goal: energy delivered in time; share of trucks leaving with less than asked | Goals | none yet | product goals exist; "in time" per vehicle: no |
| Cost of a truck leaving late or not full | Goals | none yet | lost-production value per unit of product yes |
| Offices, workshop, cooling of trailers | Demand and growth | none yet | yes |
| Solar on roofs and canopies (area limited), battery, backup set | Network > unit; Space | none yet | units yes; area as a limit: unknown |
| Battery duty: power, hours, cycles per day, ageing | Network > battery | none yet | size yes; cell wear by use is counted in the sizing (`solver/battery_wear.py`) and in the money case |
| Transformers and feeders to charger groups; simultaneity | Network > diagram | none yet | yes (load flow), simultaneity from the schedule |
| Charger harmonics, power factor, unbalance | Technical limits | fields exist | screen |
| Charger failure rate and repair time; spare chargers | Failures | none yet | yes as unit failures |
| Growth: share of electric trucks by year | Demand and growth | none yet | yes (four ways, when built) |
| Hydrogen refuelling | "Add an energy type or product" | none yet | carrier yes |
| Time step | Years and hours | hourly today | finer than hourly inside the plan: unknown |

## 2. Jobs (first-click test)

1. Upload a gate log (arrival, departure, kWh asked) and use it as the charging need.
2. Set 20 chargers at X kW and 4 megawatt chargers, sharing one power cabinet.
3. Cap the site at the agreed power and see which trucks wait and how long.
4. Allow charging to be delayed within the stay and compare battery size.
5. Enter the operator's offer: more power from a chosen year, non-firm until then.
6. Set the peak-based grid charge and see the cheapest mix of battery and managed charging.
7. Lose one transformer on a Monday morning: trucks not served.
8. Raise the electric share of the fleet evenly from the first to the last year.
9. Read harmonic distortion at the connection with all chargers on.
10. Table of every charging session: asked, delivered, start, end, late or not.

## 3. Results I expect, in depth

- Sessions served in time, late, not full: count, share, kWh missed, by hour of day and by stage.
- Peak at the connection and how often the cap binds; waiting time distribution.
- Battery: cycles per day, energy through it, what share of peak it shaved; solar used on site against exported or cut.
- Cost per kWh delivered to a truck, split into energy, grid charges, equipment.
- Loading of transformers and feeders in the worst quarter hour; harmonics and power factor.

## 4. What an expert of this industry will check first

- The need is arrivals, energy per stop and stay time (spec). A night-time shape, the only thing the code has, hides the peak and the flexibility; it must not be the silent default for a depot of passing trucks.
- Charging peaks last minutes to under an hour; an hourly plan understates the connection and battery power. Say at the result what the time step can and cannot see.
- The driver's legal break sets stay time for passing trucks (Regulation (EC) 561/2006: 45 minutes after 4.5 hours of driving): offer it as a named, sourced choice.
- "Limited grid connection" is the reason the template exists: the agreed power, its waiting time and its non-firm terms must be first in Network, not under "More".
- Words: charger, charging session, stay time, state of charge, megawatt charging, gate log. Not "berths", "halls", "offtake".
