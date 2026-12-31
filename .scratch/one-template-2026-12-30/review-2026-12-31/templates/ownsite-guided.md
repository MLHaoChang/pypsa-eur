# Your own site (`eh_site`), built from nothing: the Guided reader

Read from current master (`wt-master`, 01dbd662b0, 31 December): `pypsa-gui/backend/project_templates/eh_site.py`, `eh_templates.py` (shared values), `business_case_presets/eh_site.json`, `services/run_profiles.py`, `services/reliability_goal.py`, `models/commercial.py`; spec.md, functions.tsv. "Template" = the value the code ships for site type "Other site". My own answers are those of one example owner, marked (mine); they are not facts.

## 1. Who I am

Owner of a frozen and chilled cold store that fits none of the examples. (A dairy owner reads the same pages; where the dairy differs it is said.)

- **By heart:** pallet places and chamber temperatures; that frozen goods must stay at −18 °C or colder (Council Directive 89/108/EEC); how many hours a closed chamber holds its temperature; what a spoiled chamber of goods is worth and what my insurer covers; compressors, their kW and which ones run in summer; the electricity bill (kWh a year, highest kW of the month, price); the connection contract in kVA; my one diesel set and when it was last tested; roof area; the plan to add a chamber in 2030 and electric forklifts and trucks. Dairy: litres a day, milk at 6 or 8 °C at most (Regulation (EC) 853/2004, Annex III, Section IX), pasteurising and cleaning with steam from a gas boiler, a batch lost when the line stops.
- **Not:** MW (I think in kW and kVA); "critical share"; "fault level"; "energised"; UPS sizing; what a battery of "4 hours" is; "islanding", "ride-through", "N-1"; a discount rate; whether solar on my roof needs the operator's consent.

## 2. My path through the Guided steps

Each row: my question → my answer → template value if I can't answer → "Why do you need this?" → effect.

| Step | Question in my words | My answer (mine) | Template value ("Other site") | Why | Effect on the result |
|---|---|---|---|---|---|
| Start | What kind of site is it? | none of the five fits | Industrial, Commercial, Hospital, Campus, Other; each fills every value | a starting set of values | every default below |
| 1 Place | Where is it? | my address | none; the sun curve is a fixed made-up July week, the same anywhere | sun, heat of the day, grid rules | today: nothing (the place is not read by this template) |
| 2 Years | From when, until when? | 2027 to 2045 | first year 2027; end 2045 | how long the equipment must pay | cost over the years |
| 3 Site today | How big is my connection? | 2,000 kVA | 12 MW | the most I can draw | what must be built on site |
| 3 Site today | From when is it available, and how much? | now, in full | full size from the first year | a larger connection can come years later | units needed until then |
| 3 Site today | Voltage | 20 kV, on the contract | 20 kV grid and 20 kV site (set by connection size, not asked) | which equipment fits | grid checks |
| 3 Site today | How strong is the grid at my gate? | can't answer | 20 times the connection (assumed) | whether solar and batteries disturb the voltage | grid checks only |
| 3 Site today | Which generators do I have? | 1 diesel, 800 kW | 2 diesel, 2 MW each | they exist and cost nothing more | less to build |
| 3 Site today | Solar today? | none | 1 MW | as above | energy bought |
| 3 Site today | Battery today? | none | none | as above | |
| 3 Site today | Is anything on a UPS? | control room and IT only, 20 kW, 10 min | sized by the program: 1.1 times the must-stay-on load, 15 min; at least 10 min | bridges until the diesel carries the load | whether the "grid lost" study runs at all |
| 4 Needs | What is my highest load? | 1,200 kW in a July afternoon | 5 MW in 2027 | sizes everything | everything |
| 4 Needs | Which part must never stop? | compressors of the frozen chambers and controls: about half | 30 % of the load | this part is served first and gets double supply lines | units and cost for reliability |
| 5 Growth | What comes later? | 2030: new chamber, 1,600 kW; 2035: electric trucks, 2,200 kW | 7 MW in 2030, 9 MW in 2035; at most 3 steps | later load needs later units | what is built when |
| 6 Hour by hour | How does the load run over day and week? | around the clock, higher on hot afternoons and when goods come in | "Nearly flat"; other shapes: two shifts, office, hospital, teaching day | when grid, sun and battery are used | energy cost, solar and battery size |
| 7 What may be built | May the program add diesel or gas sets, up to how much? | yes, no more than 1 MW (space, noise permit) | yes, up to 8 MW per step | backup and peaks | investment, reliability |
| 7 What may be built | Batteries? | yes, one container bay | yes, up to 5 MW per step, always 4 hours | shifts energy, carries the must-stay-on part | investment, reliability |
| 7 What may be built | Solar? | yes, my roof: about 1 MW | yes, up to 3 MW per step, roof price | cheaper energy by day | energy bought |
| 8 Prices | What do I pay for electricity? | my supply contract and the operator's sheet | 70 EUR/MWh with an evening rise to 110; grid fee 35 by day, 20 at night; no charge for the monthly peak | decides whether solar and battery pay | all money figures |
| 8 Prices | What does fuel cost? | my diesel invoice | diesel: 260 EUR per MWh of electricity (assumed, "not a published price"); gas: the gas price over the set's efficiency (41 %) plus upkeep, which gives the earlier 165 | cost of running the sets | running cost |
| 9 Reliability | How many hours a year may the must-stay-on part be without power? | fewer than the hours my chambers hold | none set by the template; the app assumes the goal of the grid type "weak and flexible" (figure not read) and marks it assumed | the plan is built to meet it | units and cost |
| 9 Reliability | What does an hour without power cost me? | nothing for 6 hours, then the goods | 5,000 EUR per MWh not supplied | weighs outage against investment | units built |
| 9 Reliability | Must the site carry on without any flicker when the grid fails? | no; a few minutes dark is fine | off | "on" keeps a battery ready at all times | higher cost |
| 10 Outages | How often does the grid fail here? | twice a year, an hour each (my log) | out 0.2 % of the time, 12 h to repair (assumed, no source) | main cause of hours without power | reliability |
| 10 Outages | How often do my own units fail? | can't answer | sets: 3 %, 24 h; lines to the must-stay-on part: 0.5 %, 72 h; both lines never fail together | backup that fails is no backup | reliability |
| 10 Outages | Hard weeks | can't answer | heatwave 0.3 a year (load +10 %, sun −15 %); dark still week 0.5 a year (sun 10 %) | tests the plan in bad weeks | reliability |
| 11 Technical limits | Without the grid: how long must it run? | can't answer | 24 h running, 24 h of fuel, one spare set; frequency 47.5 to 51.5 Hz; sets start in 10 s | whether the sets can pick up the load | grid-lost verdict |
| 12 CO2 | A limit or a price on CO2? | customer asks for a figure | grid 0.35, diesel 0.27, gas 0.20 t per MWh; no limit | counts emissions | CO2 figure |
| 13 Money | What return, what price rise? | my bank's rate | 7 %, all own money, 2 % a year rise, German tax, municipal rate 400 % | compares spending now with savings later | what pays |

**Inputs of the template with no place I can see, or with the wrong question** (each changes the result):
- the load is one July week repeated for every year: my winter and my hottest day are not there, and no page says so;
- the hourly price curve (70 to 110 EUR/MWh) and the day and night grid fee are fixed in the code;
- battery length has no question (4 h; can be changed by hand or by the assistant's run); battery loss (5 % each way) and the sets' efficiency (library value) neither;
- "no charge for the highest kW of the month" in the shipped tariff: on my bill that charge is the reason to buy a battery. The tariff model does know such a charge (per kW and month), so it can be added, but no question leads me there;
- power factor 0.95 (the code: "a corrected value, motors without compensation are lower"; mine is all motors);
- the size of the two lines to the must-stay-on part (twice that load) and "both never fail together";
- the UPS: left empty, the program adds one of 1.1 times my must-stay-on load; a smaller one is refused (my 20 kW stops the create, unchanged on master); typing 0 is accepted and switches the grid-lost study off;
- in the grid-lost study new sets take the unit size of my existing ones;
- limits: 3 growth steps, 8 sets, 500 MW; end year 2045 "fixed" in today's form.

**What I would bring and find no field for:**
- **Cold kept in the goods.** A closed frozen chamber holds for hours; I can switch compressors off at the evening price peak and during a short grid fault. This is my cheapest "battery" and my real reliability figure. No place; the template still has two electrical loads only (unchanged on master).
- Need for cold or heat as its own need: the cold store's cold, the dairy's steam at pasteurising temperature and hot water for cleaning (gas boiler today), heat taken back from the compressors.
- Load that follows outside temperature; load by product intake (dairy: morning milk collection, seasonal).
- Different stop times per part: frozen chambers hours, chilled chambers less, the dairy's pasteuriser zero (a stop loses the batch and forces a cleaning cycle).
- Roof area in m² instead of solar MW; gas connection; truck and forklift charging; kVA (kW is there: the assistant's intake shows these values in kW and stores MW).
- Offered without a figure in the money part: product sales, service fee, payment for being switchable, staff, maintenance.

## 3. The decisions that are really mine

- **What may stop, and for how long:** frozen chambers up to my holding time, loading docks and offices a day, controls never → decides the "must never stop" part and whether a diesel start of seconds is good enough.
- **What a missed delivery costs:** the goods of one chamber, my insurer's excess, a customer's penalty → higher cost justifies a second set or a battery; a low one says "live with the grid".
- **Growth in steps:** build the 2030 chamber or not; electrify trucks in 2035 or later → each step may need a bigger connection, with the operator's waiting time.
- **What is on site today and stays:** keep the old diesel, replace it, or only use it in emergencies → an old set that is kept costs nothing but may fail.
- **Limits of space and permits:** roof for solar, one bay for a battery, noise and running hours of diesel sets → caps on what the program may build.
- **Bigger connection or own equipment:** ask the operator for more, or cover peaks on site → a fee and a wait against an investment.
- **Goal:** lowest cost, lowest CO2, or never losing goods → the three give different equipment lists.
- **Flicker-free or not:** a short blackout is fine for me → saying "no" saves a battery that is always held ready.

## 4. What my site consists of

- Gate: one 20 kV cable from the operator, my transformer(s) 20 kV / 400 V, a main board.
- Loads as I name them: frozen chambers (compressors), chilled chambers, blast freezer, loading docks and doors, defrost heaters, forklift chargers, offices; later truck chargers. Dairy: reception and milk cooling, pasteuriser and separators, filling line, cleaning, cold store, boiler house.
- Own units: diesel set beside the plant room, roof solar, battery container, small UPS in the control room.
- Not electrical but part of my site: the refrigeration plant (ammonia or CO2 circuit, condensers on the roof), the chambers as a cold store, the dairy's steam and ice-water system.
- Diagram: grid, transformer, main board, a "must never stop" board with two lines, my loads by name. Plan and 3D: one big insulated hall with docks, plant room, roof solar. Map: one plot.

**Would look wrong to me:** an empty canvas with no first question ("what do you make or store?"); two anonymous loads "critical load" and "general load"; "IT load" on the UPS (the code calls my protected load that); halls and racks; a 110 kV connection for a site of my size; a UPS as big as my compressors; MW with one decimal for a 1.2 MW site; solar drawn on the ground; the refrigeration plant missing; a hospital's or a factory's shift curve as my day.

## 5. The result page's first three lines, in my words

1. "Your frozen chambers stay supplied: X hours a year without power, worst in 2035 (after the trucks), against your limit of Y."
2. "Build in 2027: roof solar A kW and a battery B kW; in 2030 a second set of C kW. Investment D EUR."
3. "Your energy bill falls from E to F EUR a year; CO2 from G to H t."

Beside it: how many values were assumed, and "calculated for one summer week".

**For my board (my partner, my bank, my insurer):** what to buy and when; the yearly bill with and without it and the years to pay back; hours without power before and after; what the insurer needs to hear (backup tested, fuel for how many hours); the size of connection to request and by when.

## 6. Ten questions for the assistant

| # | Question | A good answer needs to know |
|---|---|---|
| 1 | None of the site types is a cold store. Which do I take, and what do I change first? | the five presets and their values; that "Other" is nearly flat; the three values that matter most (highest load, connection, must-stay-on part) |
| 2 | My bill says kWh and kVA. What do I type? | my figures; that kW is accepted; that kVA is not kW (the 0.95 it assumes) |
| 3 | What counts as "must never stop" in a cold store? | my list of loads; that the frozen goods hold for hours; that this cannot be entered today |
| 4 | Can my chambers act as a battery? | that the template has no cold store or shiftable load; what to add; never a made-up saving |
| 5 | I have no UPS. Why does it insist on one? | the 1.1 times rule, the 10-minute minimum, that without a UPS the grid-lost study is switched off |
| 6 | Is one diesel set enough? | failure values of sets and grid; the "one spare set" rule; my result's hours without power |
| 7 | Does a battery pay against my peak charge? | that the shipped tariff has no charge for the monthly peak; that one can be added per kW and month; where |
| 8 | The result is for a July week. What about January and my hottest day? | one week repeated (the builder can take a full year, but the own site is still built on the week); the two hard-week tests |
| 9 | How much solar fits on my roof? | that it asks MW, not m²; where the 3 MW cap comes from; it may not guess my roof |
| 10 | What do I ask my grid operator for? | connection size per step, date available, grid strength at the gate, outage record, consent for solar and battery |

Public sources named: Council Directive 89/108/EEC (quick-frozen food at −18 °C or colder); Regulation (EC) No 853/2004, Annex III, Section IX (raw milk at no more than 8 °C with daily collection, 6 °C otherwise; check the current text). All money and size figures of my site are examples of one owner, not sourced facts.
