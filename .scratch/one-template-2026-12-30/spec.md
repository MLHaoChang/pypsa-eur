# One template per kind of site (TEMPLATE-MERGE-1)

Owner's rule: one choice per kind of site; growth over the years is an input; the reliability goal holds in every stage; front end and back end are merged, and nothing that only one of two versions covers today is lost.

## Target

| Today | Then |
|---|---|
| `eh_datacenter`, `eh_datacenter_staged` | Data centre |
| `eh_h2_hub`, `eh_h2_hub_staged`, `eh_ammonia_staged` | Hydrogen and ammonia hub (product: hydrogen, ammonia or both) |
| `eh_microgrid`, `eh_microgrid_staged` | Island microgrid |
| `eh_concentrator_staged` | Mining concentrator |
| `eh_ipp_hybrid` | Wind and solar with battery |
| `eh_site` | Your own site |

Inputs: load at the start and at the end, first year, years to plan, number of stages (1 = all built at once), grid connection per stage, reliability goal. The owner's example: 100 to 1,000 MW over 20 years. Existing projects keep opening as they are; no repair code (OLD-PROJECTS-1).

## What only one version covers (read on master 87926ac9; paths under `pypsa-gui/backend/`, `~` = approximate line)

| What | One stage | Several stages | Where |
|---|---|---|---|
| Integrated design | yes | refused | services/integrated_design/engine.py:514, reliability.py:317 |
| Island study, fuel, grid-readiness island rows | yes | refused | services/solver/island.py:170-200, 1140; services/adequacy/grid_readiness.py:2718 |
| AC load flow | yes | refused with stages | services/validation_service.py:401-412 (issue 43 rests half built) |
| Apply a point of the cost and reliability curve | yes | refused | services/adequacy/front_runner.py:343-348 |
| Sizing loop, contingency dispatch, linked periods, rolling horizon | yes | one period or refused | sizing_loop_runner.py:504, solver/contingency_dispatch.py:144, solver/linked_periods.py:128, validation_service.py:1068 |
| Coupling and margin loops | one year | judge the average over the years | coupling_loop_runner.py:833, margin_loop_runner.py:1074 |
| Losses of import and transformer (data centre) | modelled | set to 1.0 | project_templates/eh_templates.py:1286 |
| Investment case rules and chapter (data centre) | missing | yes | services/run_profiles.py:795-853 |
| IT load can be changed | yes | read-only | frontend/src/pages/hubDesign/dcLoadForm.ts:153, 207 |
| Verdict per stage | n/a | yes | services/adequacy/eh_study.py:925-977 |
| Fuel cell, CCGT and gas turbine candidates (data centre) | yes | removed | eh_templates.py:1137-1142, 1281 |

`is_multi_period` and `has_stages` (services/period_utils.py:35-54) are used unevenly, so "one stage" must not simply become a network with one period before the guards are changed.

## Parallel paths to merge

Builders and stagers (eh_templates.py ~1185-1324, eh_staged_hubs.py ~140-240, eh_site.py:473), planning years (eh_templates.py:1050-1102), finance builders, island configuration, run profiles and their levers (run_profiles.py:909-916, 1362), registries keyed by template id, two hydrogen business cases, tiles and forms in the front end.

## Limits that stop the owner's example

3 stages; IT load fixed at 12/24/36 MW; connection 55 MW; grid source 500 MW; transformer 80 MW; new gensets 40 and batteries 30 MW per stage; fuel cell 20 MW; own site up to 500 MW per stage. Priced transformers end at 40 MVA.

Not read: `smoke/`, period support inside the Monte Carlo and ranking engines, report builders, tests.

## Pictures and start pages

`pictures/realistic` and `pictures/drawn`, both made by us (`pictures/source`; sky and ground from Poly Haven, CC0). The hospital carries an H, not a red cross. Design: start page, choice of site, growth form.

## Owner's answers, 30 December

- Pictures: the realistic ones (TEMPLATE-PICTURES-2).
- Time: plan and build after the usage reset of 4 January, right after the five faults that can show a false pass (TEMPLATE-MERGE-2).
- Design (DESIGN-NEXT-1): one start page (projects with picture and state, one way to start), red only for actions, plain words instead of program words, a calmer Expert view. The start page comes with this package; the other three with "clear way through".

## All templates, and a template is a starting point (TEMPLATE-MERGE-3)

The data centre is only the example. Binding for the plan:

1. **One calculation path for every template**, including the concentrator, wind and solar with battery, and your own site, which have no twin. A template is data (equipment, load, prices, goal, defaults), not its own code. The builders, stages, finance, island settings and run settings above become shared code that reads this data. A branch on a template id in a calculation needs a written reason.
2. **Every study works for every template**, with one stage or several. Where a study makes no sense for a site, the app says why.
3. **Everything a template sets can be changed**: load and profile, years and stages, grid connection, equipment and sizes, prices, failure data, goal and limits. No read-only template value (today: the staged data centre's IT load).
4. **It can be extended**: add equipment or a load the template does not have (for example hydrogen at a data centre), and switch studies on or off. Added items count in sizing, reliability, load flow, cost and compliance like the template's own.
5. **Defaults are marked** as template values until the user changes them (SOURCE-FLAG-1), and one value can be set back to its default.

Acceptance: a test over all templates runs the same chain with 1 stage and with several, changes one value of each group in point 3, adds one item from outside the template, and checks that every later step uses it.

## Realistic calculation, any years, any growth (GROWTH-PATH-1)

1. **Back end: realism before simplicity**, for every template. Simplify only where data is missing or the chain would pass 24 hours (ACCURACY-FIRST-1, RUNTIME-24H-1), and say so in the result.
2. **Front end: Guided and Expert for every template**, on the same calculation and the same data. Guided asks the few questions that matter; Expert opens all of them. Switching never changes a value.
3. **Years:** any number of expansion years, freely chosen, up to 2060 (for example 2027, 2030, 2035, 2040, 2045, 2050). Today: at most 3 (`eh_templates.py:977`, `eh_site.py:164`), 2025 to 2060. The cap goes; a run that would take over 24 hours is announced before it starts.
4. **Load between two expansion years**, chosen per interval and per load:
   - stays the same, then jumps;
   - grows evenly to the next year's value;
   - grows by a percentage a year;
   - own value for each year (typed or uploaded).
5. **Growth inside a stage must count.** Today a stage's load is flat at its first year's value (`services/solver/load_growth.py`: the factor belongs to the period's start; templates never interpolate, `eh_templates.py:965-974`). With growth, the last year before the next expansion is the hardest one. So:
   - equipment and grid connection of a stage are sized for the highest load before the next stage;
   - the reliability goal, load flow and grid compliance are checked in every judged year of the stage (every year in which load, units, connection or ageing could be hardest); each check names its own worst year;
   - energy, fuel, CO2 and cost follow the load of every year, not the first year times the number of years.
   Falling loads work too: the hardest year is then the first. Ageing of batteries and solar and the growth of the load meet in the same year, so the check uses both values of that year.
6. Any single year between the expansion years can be run on its own on the design as built by then.

Acceptance: a load growing evenly from 250 to 450 MW between 2030 and 2035 is served in 2034; a design sized only for 2030's load is shown as missing the goal. "Stays the same" gives today's figures exactly.

## Every energy type and product, needed and produced (CARRIER-FLEX-1)

1. **Back end: any energy type or product in any template**: electricity, heat (with its temperature level, steam included), cooling, hydrogen, ammonia, concentrate, fuels, and types the user adds with their own unit. No list of allowed types per template, and no branch on a type's name outside one shared description (unit, energy content, CO2, storable or not).
2. **Needed and produced are entered the same way**, per type:
   - needed: highest load, hourly shape, growth over the years (the four ways of GROWTH-PATH-1), what happens if it is missed (cost, make-up period), reliability goal;
   - produced: own equipment (existing or to be sized), purchase, sale, storage, and output growing over the years (the same four ways), as a contract to fulfil or as an upper limit.
3. **Conversions connect the types** and are sized together with the rest: for example electrolyser, fuel cell, combined heat and power, heat pump, boiler, chiller, ammonia synthesis. Waste heat (data centre, electrolyser) can serve a heat need. Each has efficiency, failure data and cost with a source (SOURCE-FLAG-1).
4. **Every study covers every type.** An outage that stops the electrolyser must show in delivered hydrogen; a lost boiler in heat not served. Load flow and grid compliance stay electrical and take the electrical side of every conversion. Hydrogen and heat networks inside the site are transport with limits and losses unless a pressure or temperature model is asked for; the result says so.
5. **Front end: only what the template needs, in its own words and units.** Guided shows the types of the template; "Add an energy type or product" opens the rest. Expert shows all.

| Template | Shown at first | Often added |
|---|---|---|
| Data centre | electricity (MW), cooling | waste heat sold, hydrogen for backup |
| Hydrogen and ammonia hub | hydrogen (t/day), ammonia (t/day), electricity | oxygen and heat sold |
| Island microgrid | electricity | heat, drinking water |
| Mining concentrator | concentrate (t/h), electricity | heat |
| Wind and solar with battery | electricity sold (MW) | hydrogen sold |
| Your own site | electricity; the site type proposes heat or steam (hospital, industry) | any |

The columns are a proposal; PARAM-REVIEW-1 settles the fields.

Read on master 87926ac9: the own-site template has electrical loads only (`project_templates/eh_site.py:623-624`); the data centre's cooling is an electrical load (`eh_templates.py:844`), and its need for cold is not modelled; load growth already works per type (`services/solver/load_growth.py`); missed hydrogen and heat can be reported per load (`services/adequacy/multi_energy.py`); delivered share of a product under failures exists (`services/adequacy/product_reliability.py`) but is not shown yet. Reuse all of these.

Acceptance: a hospital on "your own site" with electricity and heat, and a data centre with added hydrogen backup, run the whole chain; failing the unit that serves the added type lowers that type's result.

## Three new templates (PORT-TEMPLATE-2, NEW-TEMPLATES-1)

Built after the merge, as data on the shared calculation, in this order. That makes them the test of the merge: a new template that needs its own calculation code shows a gap in it. With "your own site" the page then has nine cards.

| | Needs | Supply and equipment | Delivers by default | Can be added |
|---|---|---|---|---|
| **Port** | cranes, refrigerated containers, buildings, trucks and handling vehicles (charging), ships at the quay (by calls and hours in port) | grid connection, solar, wind, batteries, backup; electrolyser, bought CO2, methanol synthesis, tanks | shore power to ships; e-methanol as ship fuel | ammonia, hydrogen, LNG or bio-fuel trade, cooling, heat |
| **Industrial plant** | electricity and process heat (temperature level, steam) around the clock, cooling | grid, boilers (gas, electric), heat pump, combined heat and power, heat store, batteries, waste heat | the plant's own supply | hydrogen as fuel or feedstock, heat or power sold, CO2 captured |
| **Truck charging depot** | charging by arrivals, energy per stop and stay time; offices | limited grid connection, solar, batteries, backup | charging energy | hydrogen refuelling, managed charging, power sold |

- **Goals:** port and depot: energy delivered to ships and trucks in time; e-methanol: 99 % of the contracted year, make-up within a month (PRODUCT-GOAL-1, LATE-DELIVERY-1); industrial plant: electricity and heat each with their own goal.
- **e-methanol** needs a CO2 source with price and origin; its CO2 counts under the same switch as removed CO2 (off at first).
- **Load figures first:** arrivals, crane, refrigeration, shore-power and steam figures with a public source, before anything is built. Assumed figures are marked.
- **Growth** as in every template: more berths, a larger share of electric trucks or new production lines over the years.
- **Places** for the three examples: not chosen; ask the owner. Pictures: `pictures/realistic/port.webp`, `plant.webp`, `depot.webp`.

## Decided by the owner on 30 December, 14:3xZ (STEP-ORDER-1, LEGACY-1)

`functions.tsv` is the binding list: 496 functions, the first 481 of today's app (doubles merged), each with its Guided step, Expert section, what each of the nine templates shows (A always, M under "More", H hidden but can be added) and whether it may differ per scenario. Evidence paths are from master 87926ac985.

1. One path for every template: place, years, site today, needs and products, growth, hour by hour, what may be built, prices and contracts, reliability, outages and maintenance, technical limits, CO2, money, check, result. Expert has the same functions in its project tree.
2. Each goal, and each other input, is set once, in its own step; elsewhere it is shown with a link. Load size today: step 4; its growth: step 5; its shape: step 6; the data centre's load (C08): step 4, its cooling plant: step 7; years: step 2 only; size of the grid connection today: step 3, larger: step 7; grid outages and time without the grid: step 10, the wish how long the site must last: step 9; area for new equipment and margin: step 7. Loss of a unit: step 9; step 11 only shows it. Capacity of one unit: step 7, group Technical (A26). Every engine reads it from there.
3. Everything that changes the result is in both modes. Rare inputs are under "More".
4. A scenario branch stores only what is different and follows its parent for the rest, also when the parent changes later. "Three futures" becomes ready-made branches for every template. More than two branches can be compared.
5. "Do I need a battery?" is a quick start into the same path and the same calculation.
6. One money result with both views (project; owner after loans and tax).
7. Functions without a screen that change the result get a field. The others stay with the assistant.
8. The planning-to-dynamics study stays Expert only for now (F60 to F65, F68, F69: the one exception to MODES-CHECK-1).
9. The cost of energy not supplied is asked in the reliability step, with a sourced suggestion (today it defaults to 0).

### Existing equipment and the grid connection (LEGACY-1)

- "Site today" is a single line diagram: grid connection, line, transformers, busbars, lines to each part of the site, existing generation, batteries and loads.
- Each existing unit has size, year built, condition, efficiency today, failure rate today and end of life. It retires in that year. Investment already made is sunk; upkeep and fuel are not.
- Until its end of life the user may say: is replaced, is made larger, runs on hydrogen, is overhauled, is switched off, from a chosen year.
- The least-cost calculation chooses the replacement, and replaces earlier if that is cheaper. Removal cost and remaining value belong in it.
- The grid connection has agreed power, voltage, highest and lowest short-circuit power, X/R, failures, repair time, owner, and the year it can be made larger.
- Missing in the engines today: retire and replace as a decision, change of fuel, overhaul, condition that changes efficiency and failures. Today only build year, lifetime, smallest size and a yearly limit exist. Reliability, load flow and money must read the same unit in the same year.

### Building a site and seeing it (SITE-BUILD-1, SITE-VIEWS-1, VIEW-ROLES-1)

- "Site today" starts from the template, from an uploaded single line diagram, or empty. Guided can add, change and remove every kind of unit, load and busbar, today's or planned.
- Diagram: how units are connected and how energy flows from generation to demand. It needs no coordinates.
- Map: real place. Units, the site boundary and the points of a line can be dragged. Units away from the site have coordinates. Line lengths follow the drawing. They go into the calculation after one confirmation ("Drawn 880 m, calculation uses 700 m: use the drawn length"), then impedance, cost and failures all follow.
- 3D: the campus with its boundary; units can be dragged; "With surroundings" also shows units away from the site.
- All views show one model. A change in one is a change in all.

### Clicking an asset, and assets the calculation adds (ASSET-CARD-1)

- A click on a unit, line or busbar opens its card in every view, both modes: size per stage, connection, years, highest load, failures, repair, investment, place, area.
- Added units appear in diagram, map, plan, 3D and tables with a green outline and the size of the chosen year. Sizes in all views add up to the list of what to build. Existing units keep their place.
- On the card of an added unit: change values, keep in my plan, do not build this. Any change marks the result as out of date.

### The assistant (ASSIST-EVERY-STEP-1, ASSIST-LOOK-1)

- Every step and the result, in both modes, shows suggestions for exactly that step and a way to ask something else. A typed value ("interest rate 8.5") is offered as a change to accept. The assistant never changes a value by itself and never computes figures.
- Look: an own round figure of moving dots with four moods (waiting, listening, thinking, answering). It stands still when the system asks for reduced motion.

### Where a value comes from (TEMPLATE-LINK-1)

- Every label "Template", "Library", "Source", "Assumed" is a button. It opens that value: in the template, in the project, where it comes from, library values to take, own value. Below: all values of the template, what was changed, reset.

### Result page (RESULT-REDESIGN-1)

- Order: verdict with the worst year and need in the headline, beside it the site; hours without supply before and after against the goal; three figures (investment, carbon-free share, grid checks); energy flow over the year shown on the slider; then closed rows, first "Equipment by year". "All results" holds every table.
- A goal that is reached only with assumed values says so beside the verdict.
- Expert shows the same figures as panels.

### Pictures (H2-PICTURE-1)

- Hydrogen and ammonia: an inland plant, no ship and no quay, so it differs from the port (`pictures/realistic/nh3.webp`).

### Functions with no place in the design yet

Not in the prototype; each needs a place before the build starts: F02 draft electrical file from a solved project; C19 reset one value, CSV; F03 text view, editable source, switches; A38 drag, paste and fill in tables; A69 choice of sheet and columns; B39 regenerate ticked rows; A72 confirmations (DC or AC, grid connection, money year); D50 own case with factors; F16 publish, allow unconfirmed; F44 screen and apply a control strategy; F53 freeze per deliverable; F65 edit the source of a changed value; D17 save or revert calculation settings; D07 queue several projects; D12 one-click fix of input findings; D44 own extra code; H52 pause, accept or reject a researched value; H13 scenario category and description; A49 import of a boundary or route, match tolerance and report.

## NEW-PLACES-1 (owner, 31 December 2026)

Example places for the three new templates: port = Port of Rotterdam, industrial plant = chemical area of Antwerp, truck charging depot = logistics area of Venlo. Before they are built: sourced Dutch and Belgian day-ahead prices, grid fees and grid-code rules (the app has German prices today), a free plot checked on a wide satellite view (no road, no trees, no existing plant), and a picture of each plot to the owner before it goes live.
