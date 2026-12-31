# Port, Guided reader, part 1 (31 December 2026)

Basis: spec.md "Three new templates" (no template code exists yet), libreview/template-port.md and src-loads.md, functions.tsv (port column), my trade knowledge. Marks: **(S)** sourced in template-port.md, **(A)** assumed there, **(M)** my knowledge from memory, not reread today, **unknown** = no figure. Example place: Rotterdam, Maasvlakte II.

## 1. Who I am
Technical director of a container terminal. By heart: the call schedule (which line, which ship size, arrival and departure windows, tide and pilot limits), berths and quay length, cranes per ship and moves per hour, reefer plugs and how full they are in summer, truck gate hours, yard vehicles, my contracts with the lines (berth windows, what a late departure costs me), my lease, my permits, the electricity bill and its peak charge. I plan shore power because the lines must plug in from 2030 (FuelEU Maritime and AFIR, as quoted in TNO 2025 **(S)**), and an e-methanol plant because lines ask for it as fuel.
I do not know: what a "busbar", "short-circuit power", "N-1" or "LOLE" is, how big a battery is in MWh, how an electrolyser behaves at part load, what a grid connection upgrade takes, how a day-ahead price works hour by hour, how much CO2 or water methanol needs.

## 2. My path through the steps
Columns: question in my words / my answer / what I can't answer and the default that must stand there / "Why do you need this?" / effect on the result.

| Step | Question in my words | My answer | Can't answer: default shown | Why | Effect |
|---|---|---|---|---|---|
| 1 Place | Where is the terminal, and which plot is free? | Maasvlakte II; plot drawn on the map | Weather year, grid code: default with source (Dutch grid-code rules "not collected" **(S)**) | Sun and wind at this place; rules of this grid operator | Solar and wind output; which grid checks apply |
| 2 Years | When does shore power start, when is each berth equipped, how far do I plan? | Start second half of 2028 (snippet, low **(S)**); years 2028, 2030, 2040, 2050 | Time step: 1 h | Each year you name is a year in which something is built | Number of build stages; run time |
| 3 Site today | What stands there, and how big is my contract with the grid operator? | Contracted kW from my bill (figure: unknown here); no solar, wind or battery **(A)**; standby diesel: unknown | Voltage, short-circuit power, X/R, transformer data: from the operator's connection offer, else default marked assumed | Existing equipment is paid for; the contract is the ceiling until it is enlarged | What must be bought; whether the connection is the bottleneck |
| 4 Needs and products | What uses power, and what do I deliver? | Ships at the quay: 5 berths **(A)**, 1,400 kW per ship of 14,500 TEU and more, range 600 to 3,000 **(S)**; plus 4.38 kW per reefer on board **(S, middle)**; cranes 6 kWh per move **(S, one 2010 measurement)**, 4 cranes per ship, 30 moves/h **(A)**; yard reefers 2.7 kW per TEU plug in use, 1.1 to 4.3 **(S)**; buildings, lighting: 10 % of cranes plus reefers **(A)**; yard vehicles: count and kWh per shift from my fleet (unknown here). Product: e-methanol 15,000 t/yr in 2030 **(A)** | kW per ship class (TNO Table A.1 **(S)**), kWh per move, kW per plug: defaults I can overwrite with my meter data | These are the things the supply must carry; each is asked in the unit I count in (calls, moves, plugs, vehicles, tonnes) | Peak and yearly energy; size of everything |
| 5 Growth | How does it grow? | Share of calls that plug in: 20 % in 2028, 90 % in 2030, 100 % after **(A)**; methanol 15,000, 30,000, 60,000 t/yr in 2030, 2040, 2050 **(A)**; berths and electric vehicles in steps, from my plan | Nothing: this is mine | The hardest year is the last before the next extension | Sizes per stage; worst year |
| 6 Hour by hour | When are ships at the quay, when do cranes work, when are reefers plugged? | Berth windows from my schedule (upload); else 60 % of hours occupied, stay 24 h, arrivals spread over the week **(A)**; first and last hour of a stay no shore power (connecting) **(S rule)**; summer factor reefers up to 1.6 **(S)** | No open hourly curve of a terminal exists (src-loads): the rule above builds it; say so | Two ships at once are the peak, not the yearly sum | Peak, battery size, hours at risk |
| 7 What may be built | What am I allowed and willing to build, and where? | Solar on roofs and unused ground: area in m2 from my plan (unknown here); wind: yes or no and height limit; battery; backup; electrolyser, methanol synthesis, tanks; larger grid connection, earliest year from the operator | All cost, life, efficiency: library with source. Methanol recipe default: 0.19 t hydrogen and 1.38 t CO2 per t; 10 to 11 MWh/t whole chain; synthesis own use 100 kWh/t (500 at low pressure) **(S, IRENA 2021, DEA)**; synthesis cost 0.31 M€ per t/day at 300 t/day **(S)**, too low for a small plant; shore connection 3 MVA per berth (low **(S)**), its cost: not found | Only what you allow can be chosen | Mix, investment, space |
| 8 Prices and contracts | What do I pay, and what do I sell for? | Tariff from my bill; Stedin 2025: 3.1283 €/kW/month contracted, 4.15 €/kW/month monthly peak, 230 €/month, no kWh fee **(S)**; shore-power price to ships and methanol price: from my contracts (public figure: not found **(S)**); CO2 bought: source and €/t from my supplier (range 10 to 600 USD/t **(S)**) | Day-ahead prices NL (2025 average 88 €/MWh **(S)**; hourly file not fetched yet); price path over the years | Peak charge and hourly price decide when the methanol plant runs | Running cost, income, payback |
| 9 Reliability | What may stop, for how long, and what does it cost me? | See section 3 | Cost of energy not delivered: sourced suggestion needed (default today 0; no public figure for shore power **(S)**) | This is the goal every stage must meet | The verdict; size of backup and battery |
| 10 Outages and maintenance | How often is the grid away, and when is my own maintenance? | Grid: I know my own cuts of the last years, if any; crane and plant maintenance weeks from my plan | Grid default 0.2 % out, 17.5 h/yr, repair 12 h: several hundred times the Dutch high-voltage average 2024 (1.7 min/yr) **(S)**, must be flagged; unit failure data from the library | A cut during a call is what the goal is about | Hours without supply |
| 11 Technical limits | (shown, not asked) | Nothing | All defaults; loss of one unit comes from step 9 | The cables and transformers must carry it | Grid checks passed or not |
| 12 CO2 | Do I have a CO2 target, and where does my CO2 for methanol come from? | Target from my port authority (unknown here); origin of bought CO2: biogenic or fossil | Grid 262 g/kWh NL 2025 **(S, middle)**; ship engines displaced 0.54 t CO2 per MWh shore power **(S, middle)**; "count bound CO2" off | A fuel is only "e-" with the right power and CO2 | Carbon-free share; whether the product counts |
| 13 Money | What is my budget per stage and my required return? | Budget per stage and hurdle rate from my board (unknown here) | Interest, inflation, money year: defaults with source | A cheaper mix may exceed one year's budget | What is built when |
| 14 Check | What did I leave to the template? | I accept the rest | Count of assumed values | So I know what the answer rests on | Shown beside the verdict |

**Inputs that influence the result and have no place in today's function list (functions.tsv, port column):**
1. Ship calls as the load: berths, calls per week, ship size class, hours at berth, share of calls that plug in, reefers on board, connecting time. Profile generator B24 knows shifts and offices only.
2. How many ships are plugged at the same time (drives the peak).
3. Cranes per ship, moves per hour, kWh per move; that cranes feed power back when lowering (M); figure unknown.
4. Reefer plugs: number, share in use, summer factor.
5. Yard vehicles: count, kWh per shift, when they can charge, swap or cable.
6. Shore connection per berth: MVA, and the converter from 50 to 60 Hz that most container ships need (M, IEC/IEEE 80005-1; not opened **(S)**): its loss and cost. Figures unknown.
7. What a missed or late shore connection costs: default 0 today, no sourced suggestion.
8. Methanol: contracted tonnes per year, delivery lot and interval (bunker barge), make-up period, tank size in days, lowest load of the synthesis and how long it may stand still (default in A11: lowest load 0.4, at least 24 h on, 8 h off; source not stated; "ammonia loop not read at source", methanol neither).
9. CO2 as an input with price, origin and delivery (pipe or truck) and its own tank; water for the electrolyser. Figures unknown.
10. Selling prices of shore power and methanol; penalty per tonne not delivered.
11. Usable heat from synthesis (about 20 % of input at 50 to 100 °C **(S)**) with no heat need at first: used or lost?
12. Safety distances around hydrogen and methanol, height limit for wind near cranes and shipping radar, quay strips that must stay free: these cut the free area. Figures unknown.
13. Grid fee by monthly peak (kW per month): tariff builder E04 has the unit; the port needs it as the default.
14. Rule that the power for e-methanol must be renewable and matched in time (M, EU rules for renewable fuels of non-biological origin; not reread): no place, and it changes the mix.

## 3. The decisions that are mine
Each as a choice, with its consequence in one sentence.
- **Ships at the quay lose shore power.** (a) Ship switches back to its own engines, no backup for it: cheapest, I pay the penalty or the line does. (b) Covered for the hours of a call: battery or backup sized for it. Consequence shown: € of equipment against hours per year at risk. What it costs me per hour: from my contracts; unknown publicly.
- **Reefers in the yard.** How long may they be without power before cargo is at risk: I give hours by cargo type (my claims history); the default must be marked assumed. Shorter means more backup.
- **Cranes.** A stop delays departure. I give € per hour of delay from the berth-window clauses. A crane stopping mid-lift is a safety matter, not only cost: say whether a ride-through of seconds is included.
- **Buildings, gate, IT, lighting, navigation lights.** Must stay on: I give kW, not a share.
- **Order of switching off** when supply is short: methanol plant first, then vehicle charging, then shore power, last reefers and cranes. I drag the order; consequence: which load carries the missing hours.
- **e-methanol delivery.** 99 % of the contracted year, make-up within a month (spec default). My choice: stricter (larger tank and electrolyser) or looser (cheaper, penalty). Cost per missed tonne: from my supply contract.
- **Methanol plant follows the power price or runs flat.** Flexible: cheaper power, bigger hydrogen store and tank; flat: smaller plant, higher power bill. Whether the synthesis may be turned down is a default with source, not my question.
- **Growth in steps.** Berths equipped per year; plug-in share; vehicle fleet; methanol tonnes. Later steps cost less now and risk missing 2030.
- **On site today.** Keep, replace or remove the existing diesel sets and substation, each from a year.
- **Limits.** Free area in m2 on the map; wind yes or no; grid connection can be enlarged from year X or not at all: without it, the result says what cannot be served.
- **Goal.** Lowest cost, lowest CO2, or least dependence on the grid peak: one choice, with the other two shown as figures.

## 4. What my site consists of
- **Grid connection** of the regional operator (Stedin under TenneT **(S)**) at high voltage, main transformers, a medium-voltage ring along the quay. Voltages at my site: unknown here; the page must show the ones I enter, not a data centre's.
- **Shore power:** per berth a connection point on the quay, a transformer and a frequency converter station (50 to 60 Hz), ship side 6.6 kV for container ships (M, IEC/IEEE 80005-1). Rotterdam plan: 35 points over about 8 km of quay, more than 100 MVA (snippet, low **(S)**).
- **Quay cranes** on the medium-voltage ring by trailing cable; **yard cranes and vehicles** with chargers; **reefer stacks** with plugs at low voltage (M: 380 to 460 V three-phase); **buildings, gate, lighting**.
- **Methanol corner**, away from the quay: electrolyser with its own transformer and rectifier, water treatment, hydrogen buffer, CO2 tank or pipe, synthesis and distillation, methanol tanks in a bund, loading arm to barge or bunker vessel.
- **New supply:** solar on warehouse roofs, wind on the sea wall, battery and backup beside the main substation.
- **Diagram:** electrical units on electrical busbars; hydrogen, CO2 and methanol as their own lines from electrolyser to synthesis to tank to ship. **Plan and map:** water, quay line, berths with ships, crane rails, reefer stacks, gate and roads, the plot boundary.
- **Would look wrong:** halls, racks, "IT load", cooling plant; ships drawn as generators; reefers as one building; solar panels on the container yard or on the quay apron; a wind turbine inside crane reach; methanol tanks at the quay edge without a bund; shore power as one lump instead of per berth; a plant with no quay (that is the hydrogen picture); "concentrate" or "ammonia" anywhere.

## 5. The result's first three lines, in my words
1. "Every ship that must plug in gets shore power in every year to 2050; worst year 2029, two large ships at once" (or: "X calls a year cannot be served, from 2030, because the grid connection is too small").
2. "The contracted e-methanol is delivered: N of N tonnes, latest lot made up within a month."
3. "You build this, in these years, for € X; N values are assumed."
Three figures: investment per stage, carbon-free share (and tonnes of CO2 the ships no longer emit), grid checks passed.
**For my board:** the picture of the terminal with the new units marked and the year slider; investment per year against the budget; cost per MWh of shore power and per tonne of methanol against my selling prices; what happens if the larger grid connection comes two years late; the peak charge with and without battery; the list of assumed values, the open ones first (berth occupancy, stay time and plug-in share "set the shore-power energy almost alone" **(S)**).

## 6. Ten questions for the assistant
What a good answer needs to know stands after each.
1. "Why do you want kW per ship; I know calls and ship sizes?" The size-class table and its source, the range 600 to 3,000 kW, my own call list.
2. "Two ships of 14,500 TEU arrive in the same tide: can I plug both?" My berth windows, connection per berth, contracted power, the hour's other loads; it must point to the hour, not compute.
3. "What is a busbar, and do I need two?" The diagram of my site, what fails if one is lost, in plain words.
4. "My grid operator says a larger connection comes in 2032. What do I do until then?" The connection limit per year, the result's shortfall by year, which units can bridge.
5. "How big must the methanol tank be for a barge every two weeks?" Contracted tonnes, lot size, make-up rule, the calculated tank; where to change it.
6. "Where does the CO2 come from, and does fossil CO2 spoil the product?" The CO2 input, its origin switch, the rule that applies and its source, or "not collected".
7. "Is it still e-methanol if the plant runs on grid power at night?" The rule on renewable power and matching, whether the tool models it, the carbon-free share of the plant alone.
8. "Why is the grid assumed to be out 17.5 hours a year? I had one cut in ten years." Default, its source mark, the Dutch average, how to enter my own record, effect on backup.
9. "What does a stricter goal for the reefers cost?" Only calculated points of the goal curve; if none, offer to calculate.
10. "Which of my answers matter most?" The assumed values ranked by effect on the result (occupancy, stay, plug-in share, kWh per move), with a link to each field.
A good answer always: uses port words (call, berth, move, plug, lot), names the field and marks it, gives the source or says "unknown", proposes a change only as old and new value with Apply or No.
