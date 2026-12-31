# Reader notes combined (31 December 2026)

Sources: the 19 files in this folder (11 Guided, 8 Expert; the order said seventeen, all 19 are used), BRIEF.md, uxfirst (expected.tsv, jobs.md), personas, design-rules, spec, functions.tsv, the 81 tasks and open-changes.md. Nothing here is a finding of mine; no claim of a reader was checked again in the code. No note exists for: data centre Guided, own site Expert, island Expert (it is part B of microgrid-expert). Port, plant and depot have no template code: their readers read spec and research, so "no place" there means "not named in spec". Steps: G1 Place … G14 Check, R Result. "Task n" = one of the 81; "#n" = open change. Risk left: the words large, medium and small in C are my reading of the readers' reasons, not measured.

## A. Pages that serve several templates

### Guided (keep simple: what only a power engineer knows stays a default with "Why?")
| # | Page | Change (one generic part) | Templates | Why |
|---|---|---|---|---|
| G-1 | G4, G5, G7, G8, G14, R, every card | One unit choice per need, product and store, in the industry's unit, MWh or MW in brackets: t/day, t/h, kg/h, t, litres, kW and kVA, steam in t/h at bar, trucks, calls, moves, plugs | H2, NH3, mining, island, plant, own, depot, port | "25 MW of hydrogen means nothing to me"; tanks, prices and goals are shown in MWh today |
| G-2 | all steps, diagram | Names of loads and steps from the template's word list; every load has a name the reader knows or can be removed | all | "process load 40 MW" (H2, NH3), "residential" (island, campus), "critical load, general load, IT load" (own): nobody can confirm them |
| G-3 | G3 | One question: "Is there a grid supply in normal running?" yes / no / a cable that is not used. "No" hides tariff, mainland price and grid CO2; "yes" opens tariff, grid outages, export | microgrid, island, own, depot | The microgrid template hard-codes the cable open; shown mainland values change nothing |
| G-4 | G3 | "On site today": start from the template's list or from empty; each demo unit can be removed without breaking anything; per old unit keep, replace or scrap and when | island, campus, H2, own, depot, port, plant | Solar, wind, battery, fuel cell, UPS are "existing" that the reader does not own; old sets live for ever |
| G-5 | G3 (today), G7 (larger) | The connection offer in view, not under "More": agreed power, guaranteed or not (hours cut), year it can grow, waiting list | depot, port, mining, hybrid, plant, own | It is the reason the depot template exists and the mine's first question |
| G-6 | G4 | The need is asked as counts times use, the page computes MW: trucks × km × kWh/km, calls × kW per ship class, t/h × kWh/t, t/h of steam | depot, port, mining, plant, H2, NH3 | The reader knows counts, not MW |
| G-7 | G4, G9 | "Which parts must never stop?" as a list by name with kW or MW each, several groups, and the order of switching off (drag), in place of one share | island, campus, port, plant, own, mining | "Critical share 40 %" with no word on which users; one hospital group only |
| G-8 | G4, G6 | Deliveries: steady, or in lots (size, interval: ship, barge, rail, trailer); the tank must hold a lot | H2, NH3, port, mining (has it) | Templates deliver the same amount every hour |
| G-9 | G5 | Growth typed in own units (trucks per year, tonnes, berths, a new chamber); say which units cannot grow (loop, store) and let the reader add one | all | Percent is not how they plan; fixed loop and store surprise |
| G-10 | G6, R | Ask the pattern the reader knows (shifts, arrivals, berth windows, station log, upload) and say which hours are calculated ("one summer week", "1,030 h from September") | all | Season, tanker, winter cuts and the hottest day lie outside the hours |
| G-11 | G7 | Limits of space and permit in own units: roof m², hectares, tonnes of inventory, noise and running hours; a named threshold as a hint, "not judged by the tool" | H2, NH3 (Seveso tiers), own, depot, plant, port, hybrid, island | Caps are the reader's real decision; today only MW caps |
| G-12 | G7 | Battery hours and losses: default with "Why?", in view, never a question | hybrid, own, island, campus, mining | Hours are fixed (2 or 4) and nobody says so |
| G-13 | G8 | Prices in own units: EUR/t, EUR/kg, EUR per litre with litres per kWh, the bill with its charge per kW of monthly peak | NH3, H2, island, own, depot, port, plant, campus | EUR/MWh is not on their invoices; the peak charge is why a battery pays |
| G-14 | G8 | Per product: may it be bought in (yes or no, at most x), sales price, penalty per unit | H2, NH3, port, plant (steam) | Ammonia has buy-in and penalty, hydrogen has neither |
| G-15 | G9 | "What does one stop or one missed delivery cost?" per event, hour or unit of product, and "how late may it be" (0 h to a month, per customer) | all with a product; plant, own, depot | A month of make-up is wrong for a pipeline customer; a dip of a second costs the plant as much as an hour |
| G-16 | G9 | The goal in the reader's unit and for every group: trucks full at departure, calls served, tonnes shipped, dark hours of the town | depot, port, mining, island, campus, hybrid (share of export) | The island's 3 h holds for the hospital only; "hours without supply" is wrong for a power plant |
| G-17 | G9 | "How long must the site run alone, or without a fuel delivery?" in hours or days; "break or no break when the grid fails" as a choice with its cost | island, campus, own, data centre | 24 h is far below a tanker interval and a quarter of a hospital's 96 h; "no break" is the largest single choice |
| G-18 | G10 | Own outage log; unplanned days down per process unit; planned stops as a calendar (turnaround, reline, August stop, overhaul); say it when a stop is not counted | all | Process units never fail in the model; stated maintenance is not counted yet |
| G-19 | G11 | Asks two things only: "largest thing that switches on at once" and "what must stay on when the grid is gone (MW by name)"; all else defaults with source | all | Everything else here is a power engineer's knowledge |
| G-20 | G12 | "Must the product be certified green?" as a tick; the result says "not checked" where the tool has no rule | H2, NH3, port | The plan may call grid-made product green |
| G-21 | G13 | Who owns it (company, council, public body): sets tax, loan, grant; budget per stage | island, campus, own, all | German trade tax on a council or a public hospital |
| G-22 | G14, R | "Compared with": the bill as today, diesel as today, buying the product; R lines in own units with cost per unit | all | The microgrid template has one comparison only |
| G-23 | R | Beside the verdict: what was not calculated or cannot fail (window, loop without failure data, fuel "not checked"), and the template's ready cases as a list | all; cases: hybrid | A pass that rests on these misleads |

### Expert
| # | Section | Change | Templates | Why |
|---|---|---|---|---|
| E-1 | all | Trade units first (t, kg/h, kWh/kg with LHV or HHV, MW/min, kVA), stored unit in brackets | all | CARRIER-FLEX-1 promises t/day |
| E-2 | Network | One home per value: grey price and penalty (unit cost and money case), smallest genset load (30 % island data, 0 % dispatch), restart time and smallest stop, litres per kWh and the 260 EUR/MWh, efficiency 0.68 against the priced 0.6217, transformer | H2, NH3, mining, microgrid, data centre | "One unit, two values" |
| E-3 | Network > table | All process units in one table: turndown, run times, ramp, specific energy, failures; trade names (synthesis loop, mill line, stack) | NH3, mining, plant, port, H2 | Edit in one go; no "link", "p_min_pu" |
| E-4 | Network > unit | A line "not modelled" for each usual parameter that is absent | H2, plant, port, data centre | Otherwise the expert hunts for it |
| E-5 | Network > Grid connection | All of the agreement: firm or not, curtailed hours, compensation, limit as a series, available from, Sk'' min and max, X/R | all | Three values have no screen today |
| E-6 | Inputs > Demand | Lots and schedules as input: gate log, berth schedule, vessel lot and interval | depot, port, mining, H2, NH3 | Jobs 1, 3, 4, 9 of the readers |
| E-7 | Limits > Goals | One line per goal on a site (ships, fuel tonnes, site loads; heat and electricity) | port, plant, mining, island | Three goals, one verdict line each |
| E-8 | Studies | Every study that is off or "not checked" says why (grid group off for the hybrid plant, fuel check, the moment the tie opens); the dispatch rule (least cost, full foresight) is said once | hybrid, microgrid, data centre | A HOMER user expects a strategy |
| E-9 | Studies > Cases | Run a template's cases as a set and compare in one table | hybrid (8 cases), all | Declared, not runnable |
| E-10 | Results | Per product: cost per unit split by part, delivered, late and lost with cause, stock levels; plan against exact check with the gap; the value the engine used | H2, NH3, mining, port, plant | Results in depth |
| E-11 | Results, tank sizes | The calculated hours stand beside tank and battery sizes | H2, NH3, mining, microgrid, own | A week with tanks that return to start hides a calm fortnight |

## B. One sheet per template

**Data centre** (Expert note only; no Guided reader)
- Words: grid, MV ring, transformer, UPS, PDU, rack; IT load, cooling, offices; "grid lost, UPS carries, gensets start, block pickup, chillers restart, transfer back".
- Decisions (from the Expert's jobs; a Guided reader must confirm): UPS minutes; N, N+1 or 2N; break with UPS bridge or seamless; hours of fuel on site; chillers on the critical supply or not; gensets or battery strings; connection offer per stage.
- Units: MW, minutes of autonomy, seconds, "nines" or Tier for the goal (no such entry today).
- Diagram: many UPS units at low voltage, not one 40 MW battery on the 11 kV bar; transformer with impedance; cooling behind or outside the UPS as chosen.
- Result first lines: not given by any reader.
- Never: fuel autonomy shown as met while "not checked"; gas and diesel for the same genset.

**Hydrogen plant**
- Words: electrolyser, stack, rectifier, compressor, store, pipeline or trailer bays, customer by name; no "link", "25 MW".
- Decisions: may delivery stop (never, x h, by the day); hours of store to cover; cost of a missed kg; growth by customer; what is on site (30 or 60 MW, fuel cell or none); permit tier of the store (5 t and 50 t); follow the price or run steadily.
- Units: kg/h, t/day, t, bar, kWh/kg, EUR/kg.
- Diagram: hydrogen as a pipe with kg/h, store level in t, modules not one symbol, a field of vessels.
- Result: delivered share and worst year; what to build by 2030 and investment; EUR/kg against grey plus CO2 and own green share.
- Never: ship or quay, halls and racks, "electrolyser_new_2030", MWh of hydrogen.

**Ammonia plant**
- Words: synthesis loop, turndown, hot standby, turnaround, air separation, days of cover, loading.
- Decisions: may the loop stop (never, yes, only planned); how long it may stand (warm 8 h, cold days); cost of a missed tonne (buy grey, penalty, lose the customer); 50, 100, 150 t/d or hold; tank today; stay below 200 t or accept the upper tier; cheapest, all green or never miss.
- Units: t/d, t/h, t, kg H2/h, EUR/t.
- Diagram: hydrogen and ammonia as pipes with t/h, tanks with level in t, nitrogen supply, safety distance round the tank.
- Result: share of contracted tonnes against 99 %; build list by 2030; EUR/t against 661 to 739 bought, stops per week, tonnes bought.
- Never: fuel cell, hydrogen sales, ship, "Haber-Bosch link", "__buy_nh3".

**Microgrid, campus or hospital**
- Words: campus, buildings, utility feeder, critical wards, generator house; no "island", "mainland", "subsea", "residential".
- Decisions: which buildings ride through, wait 10 s or stay dark; break or no break; hours alone (24, 96, a week); dark hours for the rest; old generators; roofs and car parks; run own units against the peak charge; goal.
- Units: MW, kVA, seconds of changeover, hours alone, litres.
- Diagram: two feeders, intake board, transformers to 400 V, per building a normal and an emergency board with transfer switch and UPS; heat.
- Result: no break and X hours alone, rest dark at most Y h; cost by stage; bill and CO2 saved with payback.
- Never: a feeder drawn open, sea, wind farm, 12 MW ground solar.

**Island**
- Words: power station, diesel sets, feeders (town, harbour, hotels, water works, hospital), tanker, sea cable only if there.
- Decisions: what may go dark and in which order; dark hours a year; days without a tanker; keep or scrap each set; wind yes or no; land; one step or three; diesel off or one always running; goal; budget.
- Units: litres, EUR per litre, litres per kWh, days of fuel, kVA, own currency.
- Diagram: each set with MW and year, tanks with days of fuel, feeders with switches; map of the whole island.
- Result: dark at most X h, worst year and season; litres saved and tanker calls; cost by building year and payback against today.
- Never: mainland values when there is no cable; units "existing" that are not; "site", "campus boundary", "grid connection" card.

**Mining concentrator**
- Words: crusher, coarse-ore stockpile, mill line (SAG, ball), flotation, shed, load-out, vessel, reline.
- Decisions: what may stop; how long a mill may be off; a short vessel (late within 30 days or never); share that must arrive; growth; the non-firm years; pile or battery; space; goal.
- Units: t/h, t, kWh/t, EUR/t of concentrate, vessels.
- Diagram: two layers, thin lines for power and thick arrows for ore, slurry and concentrate; pile and shed as stocks with a level; main transformer and incoming line; tailings and water.
- Result: vessels full or t short with cause; build list and cost per tonne of ore; weak points incl. "the 2027 grid cuts are not in this calculation".
- Never: mine as a generator, pile on the electrical bar, "ore_fine bus", "mass pull" alone, two-shift curve.

**Wind and solar with battery**
- Words: export limit, connection offer, PPA, COD, financial close, lost energy; Expert: point of interconnection, capture price.
- Decisions: battery free or fixed; share under PPA; price future; accept 70 MW or ask for more; charge from the grid; switch off at negative prices; PPA length; return; loan.
- Units: MW, MWp, MWh a year, EUR/MWh, %, hectares.
- Diagram: three units on one bar, one meter with two limits (70 out, 20 in), turbines by count, wind and solar fixed (not candidates).
- Result: battery size and what it adds, or "no battery pays"; return on equity and value; share of export delivered against 97 %, loss at the limit and at negative prices. Beside it "prices are made up".
- Never: load, critical bar, diesel, UPS, "hours without supply", a 500 MW grid source, carbon-free share (always 100 %).

**Your own site** (Guided note only; example cold store, dairy)
- Words: first question "what do you make or store?"; loads by the owner's names (frozen chambers, docks, pasteuriser).
- Decisions: what may stop and for how long (holding time of the chambers); cost of lost goods; growth steps; keep the old diesel; roof and one battery bay; bigger connection or own units; goal; flicker-free or not.
- Units: kW, kVA, kWh a year, m² of roof, hours a chamber holds.
- Diagram: 20 kV cable, transformer, main board, "must never stop" board with two lines; refrigeration plant; one insulated hall.
- Result: hours without power against the limit and worst year; what to build when; bill and CO2 before and after. Beside it "calculated for one summer week".
- Never: 110 kV, a UPS as big as the compressors, MW with one decimal, another site's shift curve.

**Port** (not built)
- Words: call, berth, shore connection, quay crane, move, reefer plug, bunkering, lot.
- Decisions: ships that lose shore power (own engines or covered); hours reefers may be without power; cost of a crane delay; kW that must stay on; order of switching off; methanol flat or following the price; plug-in share and berths per year; free area, wind yes or no.
- Units: calls, TEU, kW per ship, kWh per move, kW per plug, t/yr, EUR per kW and month.
- Diagram: shore power per berth with converter 50 to 60 Hz; hydrogen, CO2 and methanol as own lines; quay line, crane rails, reefer stacks.
- Result: every ship plugged, worst year; contracted methanol delivered; build list, cost, assumed values.
- Never: ships as generators, panels on the yard, turbine in crane reach, "concentrate", "ammonia".

**Industrial plant** (not built)
- Words: boiler house, steam header, let-down, condensate, production line, turnaround, CHP.
- Decisions: what may stop and for how long (minutes the header holds); cost of one stop and restart hours; make-up by overtime or lost; new lines; boilers kept as standby; gas allowed until year X; space and no-build zones; goal.
- Units: t/h of steam at bar and °C, MW in brackets, EUR/t of steam, tonnes of product.
- Diagram: electricity and steam as two networks joined at the units that convert; boiler house near users; fire zones.
- Result: steam and electricity there except x h in n stops; build list with connection year and EUR/t of steam; gas and CO2 saved.
- Never: quay (Antwerp must not bring a port picture), electrolyser by default, a heat pump with no source, heat as one number.

**Truck depot** (not built)
- Words: charger, charging session, stay time, bay, gate log, megawatt charging.
- Decisions: what may slip (no truck, short routes part-full, 1 in 100); for how long; cost of a late trip; way of charging (on arrival, planned, cheap hours); trucks per year; bays, roof; take 1.5 MW and wait, pay early or bridge; goal.
- Units: trucks, km, kWh/km, kWh, kW, EUR per 100 km, departures.
- Diagram: one branch per charger row ("row B: 20 × 50 kW"); chargers at the head of the bays; the real plot.
- Result: departures not full against 1 in 100 and hardest year; trucks the connection carries, what to build and ask for by when; investment and cost per 100 km against diesel.
- Never: trucks as an hourly MW curve with no arrivals, wind turbine, megawatt chargers for overnight trucks, "critical share".

## C. Inputs with no place, or not in the engine
First table: shown or asked, but not counted (19 rows). Second: missing or without a place (32 rows). Reasons are the readers'.

| Input | Templates | Today | Effect | Covered by |
|---|---|---|---|---|
| Fuel on site (24 h) as a requirement | data centre, microgrid, island | shown, reads "not checked" (gensets have no fuel store) | large: the island's main question | #3352, #3324, #3594 |
| Time to the next fuel delivery | island, data centre | shown, never counted | large on an island (tanker) | new |
| Non-firm connection 2027 (300 h at 15 MW) | mining | asked; the default hours hold none of the events | large: about 24,000 t of ore per spell | 25 (time base B09); the year run on a screen: new |
| Smallest load and run times of mills, loop | mining, NH3 | plan ignores or relaxes them; exact check on sampled weeks | large: 2030 gap 3.49 M EUR a year | #3416 |
| Planned stops (reline, turnaround, overhaul) | mining, NH3, plant, island | can be stated, "not counted yet" | medium: weeks of tonnes | 29, 50 (D49, B27) |
| Restart time after a trip (4 h) | mining, plant | dip screen only, not in reliability | medium: hours of tonnes per event | new |
| Bond Wi, F80, P80 | mining | shown; the 16 kWh/t is typed in | none: an input that changes nothing | 16 |
| Mainland price and CO2, sea cable ramp | island | shown; no effect while the cable is open | misleads only | G-3; D-1 |
| Import limit "for auxiliaries" | hybrid | no auxiliary load exists | small | new (template data, 25) |
| Battery wear cost | hybrid | steers the size, is no payment | medium: read twice or missed | 57 (wording) |
| PPA under "contracts" | hybrid | settled after the run, never sizes the battery | medium | 48, 57 (wording) |
| Eight ready cases | hybrid | declared, nothing lists or runs them | medium: they are the developer's questions | 37; a set to run: new |
| Loop and store pressure, temperature | NH3, H2 | shown only | small | 16 |
| Grey hydrogen price | H2 | money case only; the plan cannot buy | medium | 36 |
| Cooling marked critical | data centre | runs through a transfer that stops real chillers | medium | new |
| Synthesis loop, mills, tanks, wind, solar: failures | NH3, mining, H2 | none set, unit never fails, flatters the 99 % | large | #3295; 29 |
| Ride-through curve of another drive type | mining | screen uses it | small | 76 |
| The moment the tie opens | microgrid as campus | not judged (tie open in all hours) | large for a campus | 25, D-1 |
| Missed kg priced as electricity (5,000 EUR/MWh, about 167 EUR/kg) | H2 | counted, wrong price | large | 36, 50 (D30) |

| Input | Templates | Today | Effect | Covered by |
|---|---|---|---|---|
| Industry units and conversions (t/h steam to MW, kg/h, litres, kVA) | all | missing (product unit "MWh") | none on figures, blocks entry | 10, 36, 46; conversions: new |
| Grid supply yes or no; tariff, grid outages, export | microgrid | missing (hard-coded off) | large: every campus figure | 25, 48 (E04), 50 (D32); D-1 |
| Changeover kind (no break, UPS bridge, 10 s) | microgrid, data centre | fixed "seamless" in microgrid | large: battery size | 51 (F39), 48 (C33) |
| Monthly peak charge | own, depot, port, campus, plant | model has it; templates set none | large: the reason for a battery | 48 (E13), #3315, #3327, 77 |
| Arrivals, energy per stop, stay time; way of charging | depot | missing: only a night shape | large: peak by a factor 1.8 to 2.7 against 1.15 | 71 says data only: new engine or generator, D-4 |
| Ship calls, overlap of berths, connecting time | port | missing | large: sets shore-power energy almost alone | 69, as above |
| Cranes (kWh per move, fed back), reefer plugs, yard vehicles | port | missing | medium | 69; new shapes |
| Steam levels, let-down, condensate | plant | one bar per level; no let-down | medium | 36, 70; let-down: new |
| Waste heat stream; reach of a heat pump | plant | source yes; checked at input | large for the heat pump | 36, 48 (B32) |
| Cost per stop or event; per late truck, call, tonne | plant, depot, port, own | per unit of product yes; per event no | large: decides all backup | 50; per event: new, D-3 |
| Delivery lots | H2, NH3, port | field exists, not set, no question | medium: tank must hold a lot | 46, 36; question: new |
| Buy-in allowed, sales price, penalty | H2, NH3 (switch), port | NH3 partly; H2 none | large | 36 |
| Make-up period per customer | H2, NH3, mining, port | engine default 720 h, not asked | medium | 10, 50 |
| Load-out rate; demurrage; shed size as a question | mining | not set; no input | medium | 80, 36; demurrage: new |
| Order of switching off, several must-run groups | island, campus, port, plant, mining | two classes; one trip frequency per load | medium | 46 (D62, D38); order: new |
| Retire, replace, overhaul an old unit | island, campus, own, plant, port | missing in the engines | large | 34, 35 |
| Air separation 0.33 MWh/t | NH3 | left out | medium: +26 % loop electricity | new (template data) |
| Electrolyser smallest load, standby, part load, stack change, compressor | H2, NH3, port | none | medium to large | 48 (A21), 34 (E34); part load, compressor: new |
| Two efficiencies (0.68 and 0.6217) | H2, NH3 | both in use | medium | 76 |
| Green rule (hourly matching, origin of CO2) | H2, NH3, port | a carbon-free share exists; no rule set | medium: changes the mix | 51 (D36); rule: new |
| Hours calculated (one week, 1,030 h), place not read | H2, NH3, microgrid, own, mining | fixed in template or code | large: no season, no hottest day | 25 (B09), 45 (B41, B46), 47; D-5 |
| Cold kept in goods; heat or cold as a need | own, plant | missing | large: "my cheapest battery" | 36, 46 (D38); thermal holding: new |
| Space and permit caps (m², ha, tonnes, running hours) | all | area as a sizing limit: unknown | medium | 40, 41, 22, 33 (C54) |
| Island surcharge on prices; household tariff; owner's tax | island, campus | missing; German tax | medium: flatters the result | 77, 39 (E37); tariff: new |
| Litres and price per litre, fuel curve | island, campus | fields exist; template uses flat 260 EUR/MWh | medium | 48, 60 |
| Store cannot grow; loop fixed; battery hours fixed | H2, NH3, hybrid, own | fixed | large for H2 (answer is always more grid) | 25 (TEMPLATE-MERGE-3), 27 |
| Connection agreement: curtailed hours, compensation, limit series | hybrid, data centre, depot | counted; no screen | medium | 16, 48 (E02) |
| No grid charging, cycle cap, reserve markets for the plant's battery | hybrid | missing | medium | new; reserve: 48 (E23) on one path |
| P90 yield, debt sized on it; unit availability | hybrid | missing | medium: lenders ask | new |
| Sub-hourly peaks (chargers, cranes) | depot, port | hourly | medium: understates connection and battery | 08; finer step: new |
| Genset fails to start; SLA penalty; transfer and re-synchronising; chiller restart | data centre, campus | not there | medium | #3385; rest new |
| UPS forced at 1.1 × the must-stay-on load | own | a smaller one is refused | blocks | new |
| Budget per stage, loan, grant | all | exist outside the Guided steps | medium | 51 (B13, E36, E38) |
| Value for lost load "0 today" | plant, depot, port | spec says 0; no suggestion | large | 50 (STEP-ORDER-1, point 9) |

## Where readers contradict each other
1. Microgrid: the Expert reads one template ("the same template with the tie closed"); the campus Guided reader says no ("two starting data sets, not one set with other labels", closer to "your own site" as hospital); the island reader says today's start fits neither, it is a third site, an island already half converted.
2. Process limits in Guided: ammonia says turndown, run and restart times "ARE my knowledge: ask them"; port says turndown of the synthesis is "a default with source, not my question".
3. Cost of energy not supplied: port, plant and depot readers take "0 today" from spec; hydrogen, microgrid, own-site and data-centre readers find 5,000 EUR/MWh in the templates.
4. Failure data of process units: ammonia and mining Expert say none, the unit never fails; mining Guided finds published ranges in the code and cannot tell whether the template applies them.
5. Delivery lots: the two Expert notes say a field exists and counts when set; the Guided notes say "no place today". Both hold: engine yes, question no.
6. Time alone: hours by licence (campus, 24 to 96 h) against days or weeks by tanker (island); peak at midday on working days against 19:00.
7. Depot goal: Guided wants "trucks full at departure"; Expert and spec say "energy delivered in time".
8. Grid outage default (0.2 %, 12 h): port calls it several hundred times the Dutch average and wants a flag; depot uses the Dutch 12.5 min a year; the other readers accept it as assumed.
9. Plant goals: spec and Expert give heat and electricity one goal each; the Guided reader asks whether that is one question or two.
10. Battery wear: hybrid readers say it is charged by use; the hydrogen Expert has not checked whether it is on for that template.

## D. Decided (31 December 2026)
1. **Microgrid (owner, MICROGRID-START-1):** one card; first question "Is there a grid supply in normal running?"; campus and island each with their own starting data and word list.
2. **Hours (owner, FULL-YEAR-1):** the full year by default wherever the whole run stays under 24 hours; fewer hours only as a marked preview. The result always says which hours were calculated.
3. **Cost of a miss (owner, FAILURE-COST-1):** asked in the user's unit, converted in view. No per-event cost in the engine for now; the page says that a very short stop is valued by its missing energy only.
4. **Port and depot (owner, ARRIVALS-1):** the hourly need is made from calls or arrivals in the time series editor (tasks 69 and 71 need this part first); shifting single vehicles later.
5. **Process limits in Guided (coordinator, after PERSONA-GUIDED-2):** asked in plain words for units the reader runs today, default with "Why?" for units still to be built.
6. **Start of a template (coordinator, after the owner's words on legacy units of 30 December):** "What is on site today?"; only what the reader ticks is there.

Goals of the plant: heat and electricity each have their own goal (spec), shown as two lines of one question. Grid outages: the default names its source and region; the port's is checked against the Dutch value.
