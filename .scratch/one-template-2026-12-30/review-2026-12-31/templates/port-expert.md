# Port (new; example Port of Rotterdam): Expert reader, part 1

Read: `spec.md` (PORT-TEMPLATE-2, NEW-TEMPLATES-1, NEW-PLACES-1, CARRIER-FLEX-1), `models/process_unit.py`, text search of `backend/`. The template is not built: there is no code and no default, so every default below is "none yet". Nothing was run. Code searched on current master (wt-master, 01dbd662b0, 31 Dec).
Engine column: **yes** = a part for it exists in the calculation today; **shape** = only an hourly shape exists; **shown** = stored and displayed, not calculated; **no** = not found by text search (not proven absent). I give no figures of my own: where the trade has a rule, I name it.

## 1. Parameters I expect, by their usual name

| Usual name | Section I open first | Today's default | Engine |
|---|---|---|---|
| Grid connection: agreed power, voltage, Sk'' min / max, X/R, year it can grow | Network > grid connection | none yet (LEGACY-1 lists the fields) | yes |
| Dutch day-ahead prices, grid fees, grid-code rule set | Prices and contracts; Site and grid rules | none: the app has German prices (NEW-PLACES-1) | yes once data exists |
| Ship calls: arrivals per berth, hours at the quay, power per ship type | Demand and growth > shore power | none yet | no (no "shore power" or berth schedule found) |
| Shore connection: MVA per berth, 50 / 60 Hz converter, its losses and rating (IEC/IEEE 80005-1) | Network > shore connection > Technical | none yet | converter as a unit with losses: possible; frequency: no |
| Simultaneity of berths; ship connects late or not at all | Demand and growth | none yet | no |
| Ship-to-shore and yard cranes: number, peak kW, regenerated energy, diversity | Demand and growth > cranes | none yet | no (no crane load found) |
| Crane peaks within the hour (seconds to minutes), flicker | Technical limits | fields flicker_step_mva, changes per minute exist | screen |
| Refrigerated containers: plugs, kW per plug, share plugged, outside temperature | Demand and growth | none yet | no specific shape found |
| Trucks and handling vehicles: number, battery kWh, charger kW, shifts | Demand and growth > charging | none yet; shape "ev_charging" with modes home, depot, public | shape |
| Buildings, lighting | Demand and growth | none yet | yes (commercial shape) |
| Critical loads (traffic control, reefers, safety) and how long they must run | Goals; Network > load | none yet | yes (critical flag, criticality tier on units) |
| Solar, wind, battery, backup sets: existing and candidates | Network > unit | none yet | yes |
| Electrolyser, hydrogen store | Network | none yet | yes (see hydrogen-expert.md for what is missing) |
| Methanol synthesis: capacity, minimum load, run times, kWh/t, hydrogen and CO2 per tonne | Network > process unit > Technical | none yet | yes as a process unit with a recipe (A11, A27) |
| Bought CO2: price, origin (biogenic or fossil), supply limit, buffer | Prices and contracts; CO2 | none yet; counts under the "removed CO2" switch, off at first | carrier exists; origin rule: unknown |
| Methanol tank (t), bunkering lots (t per ship, interval) | Network > store; Demand | none yet; field delivery_interval_h exists | yes |
| Contract: tonnes per year, 99 % of the year, make-up within a month | Goals | today's product templates get 99 % of the contracted year and make-up within 720 h as app defaults | yes |
| Value of energy not delivered to a ship; penalty per missed tonne of fuel | Goals | none yet | yes (lost-production value) |
| Harmonics of converters and drives, power factor at the connection | Technical limits | fields exist | screen |
| Quay and plot area for new equipment | Network > unit > Space | none yet | area fields exist; as a limit in sizing: unknown |
| Growth: more berths, more electric vehicles, by year | Demand and growth | none yet | yes (four ways of GROWTH-PATH-1, when built) |

## 2. Jobs (first-click test)

1. Upload last year's berth schedule (ship, arrival, departure, kW) as the shore-power load.
2. Set one berth to 60 Hz ships through a converter of X MVA and see its loading.
3. Enter eight quay cranes with peak and regenerated power and a diversity factor.
4. Charge the handling vehicles only between shifts and cap the site peak at the agreed power.
5. Fix the methanol plant's turndown and restart time and size the hydrogen buffer.
6. Set CO2 as bought biogenic at a price series with a weekly delivery by truck.
7. Ask: which loads are shed first if the connection trips while four ships are plugged in.
8. Read voltage flicker at the connection from crane cycles.
9. Add a second grid connection in 2032 and compare N-1 before and after.
10. Table: energy delivered per ship call, and calls not fully served.

## 3. Results I expect, in depth

- Per berth and per call: energy asked, delivered, missed, with hour and cause; share of calls fully served.
- e-methanol: tonnes per year against contract, late tonnes made up within the month, cost per tonne split by electricity, hydrogen, CO2, capital.
- Peak at the connection by contributor (ships, cranes, reefers, charging) in the worst hour, per stage.
- Loading of each feeder and transformer, voltage at the quay, short-circuit levels, harmonics, flicker.
- Hourly tables for every load group and for hydrogen, CO2 and methanol stocks.

## 4. What an expert of this industry will check first

- Shore power must come from calls and hours at the quay (spec), not from a smoothed hourly shape: the peak is set by which ships overlap.
- Cranes are peaky and feed energy back; an hourly average hides both. Say what the hourly plan sees and what the screens see.
- Three different goals on one site (ships served, fuel tonnes, site loads) each need their own line in Goals and in the verdict.
- The rules that drive the size (EU AFIR 2023/1804 for shore power, FuelEU Maritime 2023/1805 for fuel) should be selectable by name with a source, never a silent default.
- Words: berth, call, shore connection, quay crane, reefer plug, bunkering. Not "halls", "racks", "IT load".
