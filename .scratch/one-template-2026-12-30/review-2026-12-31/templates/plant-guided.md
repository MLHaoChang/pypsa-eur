# Industrial plant with process heat: Guided reader, part 1

Read: spec.md ("Three new templates", STEP-ORDER-1, CARRIER-FLEX-1, GROWTH-PATH-1, LEGACY-1), `research/template-plant.md` (task 70, sources P1 to P9), `src-loads.md`, `eh_site.py` (today's "industrial" preset). No template code exists yet for the plant; "template" below means the research's starting data. Marks: **(research)** = value in template-plant.md with its own sureness; **(mine)** = a figure I hold in my own files, so here it is "unknown"; **(memory)** = public fact from memory, not opened today.

## 1. Who I am

Plant manager of a factory that runs on steam: a paper mill or a food plant (dairy, sugar, brewery, cannery).
- **By heart:** tonnes of product per day; steam in t/h and its pressure at the header; which users need which temperature (dryer, pasteuriser, evaporator, cleaning); shift plan, weekend and cleaning stops; the yearly maintenance stop; how long a restart takes and how much product is scrapped; the gas bill and the CO2 allowance bill; the age of each boiler; what the boiler house can do if one boiler trips; my permit (emissions, noise) and where there is free ground.
- **Know roughly:** the contracted power on the electricity bill (kW), the yearly kWh, that we have "a 10 kV feed" and one or two transformers.
- **Don't know:** short-circuit power, X/R, load flow, N-1, reserve, what "energy not supplied" or "firm capacity" means, how a day-ahead price becomes my bill, what a heat pump's output per kW of power is, what a larger grid connection costs or how long it takes, MW of heat for my steam (I think in t/h and bar).

## 2. My path through the Guided steps

Example site = the research's: 40 MW heat (about 58 t/h steam at 10 bar(g), 184 °C), 15 MW electricity, chemical area of Antwerp **(research, sizes assumed)**. Steps as in STEP-ORDER-1.

| Step | Question in my words | My answer | What I can't answer, default there | "Why do you need this?" | Effect on the result |
|---|---|---|---|---|---|
| 1 Place | Where is the factory? | Antwerp chemical area (research); my own address | Weather year, price zone: taken from the place (zone BE) | "The place sets sun, wind, the price zone and the grid rules." | Solar and wind yield, prices, grid fees, grid CO2 (181.7 g/kWh, 2025, research) |
| 2 Years | When does the first new equipment start, when do I extend, how far do I plan? | 2027, 2032, 2040 (research growth years), to 2050 | Money year: default | "Each year you name is a year in which something may be built." | Number of stages, running time |
| 3 Site today | What stands there now? | Gas steam boilers, count and t/h each, year built (mine). Research: 5 MW units, efficiency 0.94, life 25 yr. Grid: contracted MW (mine: unknown) | Voltage, short-circuit power, X/R, failure rate of each unit: defaults with source. Boiler forced outage 1 %, planned 0.5 weeks/yr (research) | "What you own is not paid again; it retires in its end year and then must be replaced." | Investment, when boilers are replaced, CO2 today (about 75,000 t/yr for 40 MW, research sum) |
| 4 Needs | How much steam and at what pressure and temperature? How much electricity? Cooling? | 58 t/h at 10 bar(g), 184 °C; 15 MW electricity (research). Cooling: unknown (research found none) | MW of heat: the page must convert from t/h (0.69 MWh per t assumed in research; depends on feed-water temperature and condensate return, which I know) | "Steam at your temperature decides which machines can make it: a heat pump only up to 150 °C (research P4), an electric boiler any pressure." | Size of everything; which options are allowed at all |
| 5 Growth | New lines? When, how big? Or a line closed? | +25 % heat and power in 2032 and 2040 (research, assumed). I would type tonnes of product, not percent | - | "Equipment is sized for the hardest year before the next extension." | Size per stage, grid connection, cost |
| 6 Hour by hour | How do we run: shifts, weekend, cleaning, season? | Paper: round the clock. Food: two shifts, weekend down, campaign season. src-loads shapes: night 0.19 (one shift), 0.36 (two shifts), above 0.95 (round the clock) of day; weekend 0.46 of weekday | My own meter file if I have it; else Hotmaps profile of my sector (research uses chemicals, BE: 0.954 to 1.050 of mean) | "Cheap hours only help if the plant runs in them." | How much cheap power can be used; peak fee; size of heat store and battery |
| 7 What may be built | What am I willing to put on my ground? | Electric boiler yes; heat pump if a waste-heat stream exists (I know its temperature and t/h); CHP yes or no; heat store; solar on roofs (m2 mine); battery; larger grid connection | Costs and efficiencies: library with source (electric boiler 0.11 M€/MW, heat pump 1.55 M€/MW and 2.75 heat per power, research P4). Free area in m2: I know it | "Only what you allow can be chosen. A heat pump needs a warm stream to lift." | The whole design |
| 8 Prices and contracts | What do I pay for gas, power, CO2? Fixed contract or spot? Do I sell steam or power? | Gas and power contract price (mine). Research: gas 36 €/MWh, allowance 73 to 74 €/t, day-ahead BE 82.5 €/MWh (2025) | Price paths to 2050: three ready futures. Grid fees per kW of monthly and yearly peak (Elia, research, low sureness). Gas grid fees, energy taxes: not found | "The electric boiler pays only in hours when power is cheaper than gas plus CO2 (about 53 €/MWh in 2025, research sum)." | Which heat source runs when; running cost; payback |
| 9 Reliability | What may stop, for how long, how often, and what does one stop cost me? | Per stop: scrapped product in tonnes, hours to restart, cost (mine). Which users must never lose power (control system, pumps on hot stock, lighting): MW (mine) | Goal as a share: research assumes 99.9 % for electricity and for heat; today's preset "critical share 0.4"; cost of energy not supplied 0 today, sourced suggestion to come (spec point 9) | "A higher goal means more backup. Your cost of one stop decides how much backup pays." | Backup size, battery, second boiler, investment |
| 10 Outages and maintenance | How often is the grid away? When is my yearly stop? | Grid cuts and dips last years (mine, from the shift log). Yearly stop: research assumes 2 weeks every 4 years; mine is known | Grid: 0.2 % out, 17.5 h/yr (template default; no Belgian source, research). Repair times of units: library | "Work on boilers and the grid line can be put into your own stop, when nothing is needed." | Hours without supply; whether one spare boiler is enough |
| 11 Technical limits | (only shown) Is the cable or transformer too small? | Nothing to answer | All defaults | "These are the grid operator's rules; they are checked for you." | Pass or fail of grid checks |
| 12 CO2 | Do I have a target, a customer demand, a permit limit? | Target year and share (mine). Am I in the EU allowance system: yes above 20 MW fuel input (memory) | Grid CO2 path: default | "A limit forces electric heat even when gas is cheaper." | Design, cost, tonnes of CO2 |
| 13 Money | Over how many years must it pay back; what interest does my owner ask? | Payback rule of my group (mine) | Interest, tax, loan share: defaults | "The same plan looks good at 15 years and bad at 4." | Verdict in money |
| 14 Check | Is anything still a guess? | Confirm | - | - | Run starts |

**Inputs that change the result and have no place named in the spec's step list** (each needs one):
1. Steam pressure and temperature per user group (some need 3 bar, some 10): the spec says "temperature level", not where it is typed or whether there can be two levels.
2. Unit choice t/h of steam against MW, with feed-water temperature and condensate return behind the conversion.
3. Waste heat I have: stream, temperature, t/h or MW, hours. Without it a heat pump can't be judged.
4. Cost of **one stop** and restart time. The engine counts missed energy; my loss is per event, and a dip of a second costs the same as an hour. Research found no public figure.
5. How long steam can be missing before product is lost (minutes of pressure in the header and the store). Research: no figure.
6. Start time of a cold boiler and whether one is kept hot. Not in the research.
7. My own planned stop as a time when the need is zero (research: "entered as an outage of the load").
8. Gas price, allowance price, gas grid fee, free allowances: only electricity prices are named in the step list.
9. Share of heat that must be fossil-free ("free input; no figure collected", research).
10. Bought steam from a neighbour or network (ECLUSE exists in Antwerp; price not found).
11. Cooling need: named in the spec, no figure, no shape.
12. Heat and electricity goals apart ("each with their own goal"): two questions or one?
13. Whether an electric boiler's power counts against my contracted connection: it can add up to 40 MW to a 15 MW site. Nobody asks me; I must be told.

## 3. The decisions that are really mine

| Decision | Choices | Consequence in one sentence |
|---|---|---|
| What may stop | Nothing / only non-critical users (offices, warehouse, chillers for 1 h) / whole lines in turn | Each user that may stop takes MW off the backup that must be bought. |
| For how long | Not at all / as long as the header holds pressure / one shift | A few minutes of tolerance lets a heat store or battery replace a standby boiler. |
| Cost of a stop | My figure per event, plus restart hours | Low cost means the cheapest plan accepts rare stops; high cost buys a spare. |
| Missed delivery | Make up within the week by overtime / lost sale / contract penalty | If make-up is possible, short heat gaps cost little; if not, the goal must be strict. |
| Growth | New line in 2032 and 2040 / none / a line closes | Each step sets when boilers and the connection must grow. |
| Existing boilers | Keep to end of life / replace now / keep as standby behind electric heat | Kept as standby they cover the spare need at no investment but keep the gas contract and permit. |
| Fuel | Gas stays allowed / gas only as backup / no fossil from year X | A ban forces electric heat and a much larger grid connection. |
| Space | m2 free, roof area, no-build zones (fire, explosion zones) | Too little ground removes the heat store or the solar field from the plan. |
| Permits | Emission and noise limits; grid connection waiting time | A limit on running hours of backup engines caps how they can be used. |
| Goal | Lowest cost / lowest CO2 / steam never lost | The three give three different plants; I want to see them side by side. |

## 4. What my site consists of

Should appear, in my words:
- **Boiler house:** each boiler with fuel, t/h, pressure, year; feed-water tank and deaerator; stack.
- **Steam side:** high-pressure header, pressure-reducing station, low-pressure header, steam users by department, condensate return. Steam store (accumulator) if any.
- **Process:** production lines by name (paper machine 1, dryer, evaporator, pasteuriser, CIP), each with its electricity and its steam.
- **Electricity:** grid feed (voltage, contracted MW), main substation, transformers, medium-voltage ring to the departments, large drives (refiners, pumps, compressors), compressed air, chillers and cold stores (food), emergency generator, the uninterruptible supply of the control system.
- **Other:** gas reception station, water treatment, waste-water plant, warehouse, offices, CHP if there.
- **New units:** electric boiler beside the boiler house (it needs a 10 kV feed), heat pump beside the waste-heat source, heat store, solar on roofs.
- Diagram: two networks drawn apart, electricity and steam, joined where a unit turns one into the other. Plan and map: boiler house near the users; pipe bridges; fire and explosion zones as no-build areas.

Would look wrong: halls, racks or "IT load"; a ship or quay (the Antwerp place must not bring a port picture); an electrolyser by default; steam drawn as an electrical cable or busbar; heat in MW only with no t/h; one "load" box for the whole factory; a boiler on the electricity diagram with no steam line; a heat pump with nothing to draw heat from; a solar field on the tank farm; "critical share 40 %" with no word on which users.

## 5. The result page's first three lines, in my words

1. "With this plan your steam and electricity are there in every year to 2050 except [hours] a year, in at most [n] stops; your limit was [n]. Hardest year: [year], just before the new line."
2. "Build: [electric boiler MW = t/h], [heat store], [grid connection from x to y MW in year], keep [n] gas boilers as standby. Investment [M€]; heat costs [€/t steam] against [€/t] today."
3. "Gas falls by [%], CO2 by [t/yr]; [n] values are still assumptions, among them your cost of a stop."

For my board: one page with cost per tonne of steam today and after, investment per stage, payback, CO2 and allowance bill by year, what happens in the worst outage (which lines stop, for how long), the grid connection I must apply for and by when, and the three futures of gas and power price side by side. Figures per tonne of product if I gave tonnes.

## 6. Ten questions for the assistant

| # | My question | A good answer needs to know |
|---|---|---|
| 1 | My steam is 58 t/h at 10 bar. What do I type for MW? | Feed-water temperature, condensate return, the conversion used; the page I am on |
| 2 | Can a heat pump make my steam? | My temperature per user, my waste-heat stream; the 150 °C limit and its source |
| 3 | Why does the plan keep gas boilers when I asked for low CO2? | The run's result, hourly prices, the goal and CO2 limit I set |
| 4 | What does "energy not supplied" mean for my paper machine? | My cost per stop and restart time; how the engine turns hours into events |
| 5 | A voltage dip of a second trips my drives. Is that counted? | What the reliability study covers and what it does not (dips: say so plainly) |
| 6 | My connection is 15 MW. What happens when the electric boiler runs? | Contracted power, fee per kW of peak, year a larger connection is possible |
| 7 | Do I need a battery? | The quick-start path; my critical users and how long they must run |
| 8 | Where do I find my contracted power and my peak? | What a Belgian grid invoice shows; Elia or Fluvius by voltage |
| 9 | We stop three weeks every August. Where do I enter that? | The step for planned stops of the need; effect on maintenance of units |
| 10 | Which numbers here are guesses, and which matter most? | Source mark of each value; the result's sensitivity to each |

## Skipped, and the risk

- No page was opened (part 1 excludes the drawing), so "no place" means not named in spec.md, not "missing on the page".
- The research example is a chemical site with a chemical heat profile; for paper or food the shape, steam level and stop cost differ and no sector figure was read. Hotmaps also publishes paper and food profiles (memory, not opened).
- Every "(mine)" figure is unknown here; the 20 MW allowance threshold is from memory.
