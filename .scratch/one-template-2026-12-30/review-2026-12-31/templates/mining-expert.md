# Mining concentrator (eh_concentrator_staged): Expert reader, part 1

Read: `project_templates/eh_concentrator.py` (all values and its ledger), `eh_site.py` (tariff), `models/process_unit.py`, text search of `backend/`. Nothing was run. Code read on current master (wt-master, 01dbd662b0, 31 Dec); the template files are unchanged against the 24 Dec copy apart from measured notes.
Engine column: **yes** = the plan reads it; **check** = only the operational check after the plan; **screen** = only a minutes-scale check (dips, motor start, harmonics); **shown** = stored and displayed; **no** = not in the template and not found by text search (not proven absent).

## 1. Parameters I expect, by their usual name

| Usual name | Section I open first | Today's default | Engine |
|---|---|---|---|
| Grid connection: agreed power per stage, firm or non-firm | Network > grid connection > Technical / Years | 25 MW non-firm 2027 (15 MW in 300 h, two winter events), 25 MW firm 2030, 35 MW firm 2035; "demo" | yes (the default hours hold none of the 2027 events: ledger) |
| Fault level at the connection, min and max, X/R | Network > external grid | 150 MVA, one value; site busbar 135 MVA | screen |
| Voltage levels | Network > busbar | 110 kV grid, 33 kV site; no 11 or 6.6 kV motor level, no transformers | yes as two busbars |
| Grid outage rate, repair time | Failures | out 0.2 % of time, 12 h, assumed | yes |
| Ore feed (t/h) by year, mine schedule | Demand and growth | 800 / 1,000 / 1,200 t/h, flat; an upper limit | yes |
| Ore hardness (Bond work index), F80, P80 | Network > mill > Technical | Wi 14 kWh/t, F80 2 mm, P80 150 um, "demo"; fixed, no variation over time | used once to set kWh/t |
| Specific energy: crushing, SAG, ball mill, flotation (kWh/t) | Technical | 0.8; SAG 8 + ball about 8.3, entered as 16 per line; flotation 2.0 | yes |
| Mill lines: number, t/h, year in service | Network > mill > Years | 2 x 550 t/h (8.8 MW each), a third in 2035; fixed size | yes |
| Mill minimum load, minimum run / down time | Technical | 60 %, 12 h / 4 h | check (two sampled weeks per stage); the plan ignores them |
| Largest motor (kW), start method, start current, power factor | Technical (electrical) | 6,000 kW per line, variable-speed drive; start current "demo"; power factor: a field load_pf exists on loads, none set here | screen |
| Drive type and harmonic spectrum (6/12-pulse, cycloconverter), filters | Technical (electrical) | fields exist; rectifier type not chosen, distortion "unknown" (ledger) | screen |
| Voltage-dip ride-through curve, restart time after a trip | Technical (electrical) | dips 15 %:1 s, 30 %:0.2 s, 50 %:0.05 s; 4 h to full rate; curve is of a contactor-fed drive, not a variable-speed one (ledger) | screen |
| Flicker (load steps, changes per minute), unbalance | Technical limits | fields exist; none set | screen, reads "unknown" |
| Crusher capacity | Network > crusher | 1.4 x the stage's feed | yes |
| Coarse-ore stockpile (live t or hours) | Network > store | 24 h at the 2027 feed (19,200 t); extension up to 60,000 t at 25 EUR/t, 25 y | yes |
| Flotation: capacity, minimum load, slurry surge | Network > flotation | 1,100 t/h + 550 t/h from 2035; 50 %; no slurry buffer | yes / check |
| Head grade, recovery, concentrate grade | Technical (process) | 0.6 % Cu, 88 %, 28 % (mass pull 1.89 %), "demo" | yes, as one factor |
| Concentrate shed (t) | Network > store | 40,000 t fixed | yes |
| Shipments: vessel size, interval, load-out time | Demand and growth | every 21 days, 24 h load-out; about 7,800 / 9,700 / 11,700 t (computed from the code) | yes |
| Shipment goal, make-up period | Goals | 99 % of the contracted year (app default, assumed); make-up within 720 h unless served at once; the shed may bridge an outage; unit t | yes |
| Value of concentrate not shipped | Goals | 1,300 EUR/t concentrate (about 25 EUR/t ore), "demo"; no purchase possible | yes |
| Site services (pumps, water, tailings, offices); safety loads | Demand and growth | 3 MW flat; no safety tier on loads | yes |
| Process unit failures, relining and planned shutdowns | Failures and service | none set on crusher, mills, flotation | no for these units |
| PV and battery candidates | Network > unit | PV up to 40 MW, battery up to 20 MW x 4 h, per stage; pack prices | yes |
| Diesel or gas sets (existing or candidate), emergency supply | Network > generator | none | no in this template |
| Wholesale price, tariff, demand charge | Prices and contracts | synthetic 55 to 125 EUR/MWh; tariff 35 day / 20 night EUR/MWh; no demand charge | yes |
| Stress cases | Failures and service | none | none |
| Hours calculated | Years and hours | 1,030 chronological hours per stage (two vessels), weighted to the year; full year optional (about 1 h per solve) | yes |
| Solver | Studies and Calculate > solver settings | HiGHS interior point | yes |

## 2. Jobs (first-click test)

1. Enter the operator's fault level (min, max, X/R) and read the voltage dip when mill 1 starts.
2. Change the start method of one mill from variable-speed drive to direct on line and compare.
3. Give my drive's tested ride-through curve and see trips and tonnes lost per year.
4. Add a 10-day relining shutdown per mill per year and see the stockpile and the vessel.
5. Split one mill line into SAG and ball mill with their own motors.
6. Make the feed vary with ore hardness by month (table upload).
7. Add two diesel sets as candidates for the 2027 curtailment events and run the full year.
8. Set load-shedding order: flotation air first, mills last, thickener rakes never.
9. Fix vessel size at my contract's lot and move the interval to 28 days.
10. Read loading and voltage at 33 kV with the third mill in 2035, one transformer out.

## 3. Results I expect, in depth

- Tonnes milled and concentrate shipped per stage against plan; tonnes lost at each vessel with its cause.
- Per mill: running hours, stops, hours below minimum load; plan against exact check, gap in EUR and t.
- Stockpile and shed levels over the window; lowest level and when.
- Connection: hours at the cap, energy cut by the non-firm events, what covered it (battery, PV, less milling).
- Motor start and dip table per unit: dip %, trip yes or no, restart hours, tonnes; harmonics and flicker at the connection, with "unknown" where no data was given.
- Energy per tonne milled (kWh/t) and cost of electricity per tonne of concentrate.

## 4. What fails for me today (content, not drawing)

- The headline feature, the non-firm 2027 connection, is not in the default hours. A pass for 2027 is then a pass at 25 MW firm; this must stand beside the verdict, not in a ledger row.
- The plan runs mills without minimum load and run times; the check covers two weeks. Say it at the mill's values.
- The dip curve contradicts the chosen drive (ledger says so). Template default and unit must agree or be marked.
- Mill line 8.8 MW, "largest motor" 6 MW, no transformer, no motor busbar: load flow and short circuit have little to work on.
- No failure data on any process unit, no stress case, no backup set: the reliability result rests on the grid connection alone.
- Words: mill line, SAG and ball mill, work index, throughput, relining, stockpile live capacity, concentrate, vessel. Not "link", "ore_fine bus", "mass pull" without its three inputs.
