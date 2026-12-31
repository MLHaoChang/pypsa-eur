# Truck charging depot: Guided reader, part 1

Read: spec.md ("Three new templates", STEP-ORDER-1, GROWTH-PATH-1, LEGACY-1), `research/template-trucks.md` (task 71, sources T1 to T10), `src-loads.md`, library `decisions.md` (depot charger). No template code exists yet for the depot; "template" below means the research's starting data. Marks: **(research)** = value in template-trucks.md with its own sureness; **(mine)** = a figure I hold in my own planning system, so here it is "unknown"; **(memory)** = public fact from memory, not opened today.

## 1. Who I am

Head of a truck depot in the logistics area of Venlo: 300 tractors, regional and some long haul (research's example size).
- **By heart:** every route and its km; when each truck leaves and comes back; how long it stands; which trucks double-shift; drivers' driving and rest times (45 minutes break after 4.5 hours of driving, memory, EU rule 561/2006); working days and peak season; what a late departure costs (missed slot at the customer, penalty, hired truck); the vehicle replacement plan; diesel per 100 km and the fuel bill; the yard: bays, turning circles, gate, wash, workshop.
- **Know roughly:** kWh per km of the first electric trucks, battery size from the data sheet, that we have "a connection of so many kW" and that the grid operator has a waiting list.
- **Don't know:** MW against MWh, why a peak costs money, transformer and cable sizes, short-circuit power, load flow, N-1, what a battery container can do for a yard, day-ahead prices, what "managed charging" does to my departures, what a larger connection costs.

## 2. My path through the Guided steps

Example site = the research's: 300 trucks, electric share growing, 1.5 MW connection. Steps as in STEP-ORDER-1.

| Step | Question in my words | My answer | What I can't answer, default there | "Why do you need this?" | Effect on the result |
|---|---|---|---|---|---|
| 1 Place | Where is the depot? | Venlo logistics area | Weather, price zone NL, grid operator Enexis: from the place | "The place sets sun, prices and the grid operator's rules and waiting time." | Solar yield, prices (88 €/MWh in 2025, research), fees, grid CO2 (262 g/kWh, research) |
| 2 Years | When do the first electric trucks come, when the next batches, how far do I plan? | 2027, 2030, 2035, 2040, 2045, 2050 (research path) | Money year | "Each year you name is a year in which chargers or a larger connection may be built." | Stages, running time |
| 3 Site today | What is on the yard now? | Bays, existing chargers (count, kW), diesel station, roof area (mine). Connection: 1.5 MW firm (research, assumed) | Voltage, transformer, failure data: defaults with source. Year the connection can grow: 2032 (research, assumed); I would know only what Enexis wrote me | "What you have is not paid again. The connection limits how many trucks can charge at once." | Whether the connection binds; investment |
| 4 Needs | How many trucks, how far do they drive, how big is the battery? Offices? | 300 trucks; regional 300 km/day, 0.94 kWh/km, 360 kWh battery; long haul 446 km/day, 1.02 kWh/km, 600 kWh (research T2). Offices 50 kW by day (research, assumed) | Charging loss 15 % (research T2). Energy at the meter per regional truck and day: 332 kWh, computed for me | "Km times use per km is the energy that must be in the trucks by departure." | Energy per day, charger count, peak |
| 5 Growth | How many of my trucks are electric in which year? Does the fleet grow? | 5 % in 2027, 15 % 2030, 35 % 2035, 55 % 2040, 75 % 2045, 90 % 2050 (research, assumed line). I would type trucks per year from my replacement plan | Dutch outlook as a suggestion: 1.4 % today, 90 % in 2050 (ElaadNL, research) | "The hardest year of each stage is the last one before you extend." | Peak 0.4 to 0.5 MW in 2027, 6.7 to 8.6 MW in 2050 when charged on arrival (research sum) |
| 6 Hour by hour | When do they leave, when do they come back, how long do they stand? Weekends? Midday returns? | Leave 04:00 to 08:00, back 18:00 to 22:00, 8 h overnight stay, 260 working days (research T1, T2). One in five tops up 45 minutes at midday (research, assumed) | Upload my telematics export if I have it; else the rule above, or the NREL shapes "charge on return / as late as possible / lowest steady power" (src-loads, US fleets) | "Arrival and departure times give the window in which each truck can be filled." | Peak, how much can be moved to cheap hours, battery size |
| 7 What may be built | How may trucks be charged, and what may stand on my yard? | Chargers 50 kW (regional), 100 kW (long haul), some 400 kW for quick turns; managed charging yes; solar on warehouse roof (m2, mine); battery; backup generator yes or no; larger connection when offered | Costs: charger 50 kW 985 €/kW (700 to 1,300, library, marked unsure); megawatt charger 336.6 to 460 k€/MW (research T8); connection fee 330,000 € for 1.75 to 5 MVA (research, other operator). Free area: I know it | "Only what you allow can be chosen. More small chargers and a plan beat a few large ones when trucks stand all night." | Charger count and size, battery, investment |
| 8 Prices and contracts | What do I pay for power and for the connection? Spot or fixed? Do I let others charge? | Contract price (mine). Diesel price I pay (mine) | Day-ahead NL, three futures; grid fee per kW contracted and per kW of monthly peak (2.025 and 3.10 €/kW/month, Stedin 2025 as stand-in, research); energy tax: not found | "The monthly peak is billed. One evening with all trucks at once sets the bill for the month." | Running cost, value of managed charging and battery |
| 9 Reliability | How many trucks may leave not full, how often, and what does a late truck cost? | Cost per late or cancelled trip (mine). Which routes can never slip (mine) | Goal: 99 % of trucks full at departure (research, assumed; no public figure). Cost of energy not supplied: 0 today, suggestion to come (spec point 9) | "A stricter goal buys a battery, a generator or spare chargers. Your cost of a late truck decides how much is worth it." | Backup, spare chargers, investment |
| 10 Outages and maintenance | How often is the grid away, how long? How often is a charger broken? | Yard experience (mine) | Grid, Dutch medium voltage 2024: 12.5 min/yr, mean cut 69.8 min (research T7). Charger failure rate: not found | "A cut at 20:00 hits all trucks; at 11:00 almost none." | Trucks not full; whether a battery or generator pays |
| 11 Technical limits | (only shown) | Nothing to answer | All defaults | "Checked for you against the grid operator's rules." | Pass or fail |
| 12 CO2 | Do customers or the city ask for zero-emission delivery? From when? | Customer demands, zero-emission zones on my routes (mine) | Grid CO2 path. Diesel saved per km: not found (research) | "Shows what the switch saves; a generator on diesel counts against it." | CO2 result, whether a diesel generator is allowed |
| 13 Money | Payback and interest my owner asks; subsidy for chargers? | Mine | Defaults | "Decides whether a battery now beats waiting for the connection." | Verdict in money |
| 14 Check | What is still a guess? | Confirm | - | - | Run starts |

**Inputs that change the result and have no place named in the spec's step list** (each needs one):
1. **Way of charging** as a choice: on arrival, planned to keep the peak low, as late as possible. It changes the peak by a factor (peak ÷ mean 1.8 to 2.7 on arrival, 1.15 planned, research T1). The spec lists "managed charging" under "can be added"; it should be asked.
2. Arrivals and departures as **times of trucks**, not as an hourly curve in MW. Spec says "charging by arrivals, energy per stop and stay time" but step 6 is a time-series step.
3. The goal in my unit: trucks full at departure (or km possible next day), not hours without supply. And "full" for whom: a truck with 200 km next day needs less.
4. State of the battery on return (how empty), which follows from km; and mixed fleets (regional, long haul) as groups.
5. Number of chargers and trucks per charger (one each, or shared with shunting at night: who moves the trucks? that is a driver or yard cost I know).
6. Charger power against what the truck accepts; real power about 85 % of rating (research).
7. Year and size of the larger connection as an offer from the grid operator, and what a waiting list means ("for more than 70 % of trucks no grid capacity is free", research T3). Step 3 and step 7 both touch it.
8. Fallback when the depot can't fill a truck: public fast charging on the road (price: research gives cost 0.173 €/kWh for megawatt charging, not a price), a diesel truck kept, a hired truck. This is my real "cost of missed delivery".
9. Midday top-up share and drivers' breaks (45 min) as charging chances.
10. Weekend and holiday pattern; peak season (December) as the hardest weeks.
11. Charger failures: no source, yet they decide spare chargers.
12. Letting other fleets charge by day (power sold), hydrogen refuelling: "can be added", no figures.
13. Diesel price and diesel saved, so the board sees the saving: not an input anywhere.

## 3. The decisions that are really mine

| Decision | Choices | Consequence in one sentence |
|---|---|---|
| What may slip | No truck ever / trucks on short routes may leave part-full / up to 1 in 100 departures late | Letting short-route trucks leave part-full cuts the peak without any missed delivery. |
| For how long | Not at all / 30 minutes / truck swapped for a diesel one | A tolerated half hour removes the need for spare chargers on most nights. |
| Cost of a missed delivery | My figure per late trip; hire truck per day; lost contract | A high cost buys a battery or generator; a low one accepts rare late trucks. |
| Way of charging | On arrival / planned over the night / follow cheap hours | Planned charging needs the same energy at about half the peak (research T1) but every truck must be plugged in all night. |
| Growth in steps | Trucks per year from my replacement plan / the Dutch outlook / faster for city routes | Each batch sets when chargers, battery and connection must be there. |
| On site today | Chargers, connection, roof, diesel station kept or removed | A kept diesel station is my cheapest fallback but takes yard space. |
| Space | Bays that can get a charger, roof m2, a corner for a battery and transformer | Too few bays with chargers forces night shunting or larger chargers. |
| Permits and grid | Take the 1.5 MW now and wait for 2032 / pay for an early larger connection / bridge with battery and solar | Waiting is cheap in money and caps the electric share until the year the connection grows. |
| Goal | Lowest cost per km / all trucks electric by year X / never a late truck | Each gives a different yard; I want them side by side. |

## 4. What my site consists of

Should appear, in my words:
- **Yard:** gate, parking bays in rows (numbered), which bays have a charger and of what power, quick-charge island near the gate for midday returns, driving lanes and turning circles.
- **Electricity:** grid connection (kW, voltage), transformer station, main distribution, cable trenches to the charger rows, charger cabinets (power units) with their dispensers, battery container, solar on the warehouse and on canopies, backup generator.
- **Other:** warehouse with docks, workshop, wash, diesel and AdBlue station, offices and drivers' room, trailer parking, reefer trailers on standby power if we have them.
- Diagram: grid, transformer, then one branch per charger row with count and kW ("row B: 20 x 50 kW"), not 300 single symbols; battery and solar on the main board. Plan: chargers at the head of the bays, cable reach to the truck's socket side. Map: the real plot in Venlo with its boundary.

Would look wrong: halls, racks, cranes or ships; trucks drawn as a "load" with an hourly MW curve and no arrivals; chargers in the driving lane; a solar field on the manoeuvring area; a wind turbine on a logistics plot; megawatt chargers for trucks that stand eight hours; an electrolyser by default; one charger symbol for the whole depot; "IT load" or "critical share" as words.

## 5. The result page's first three lines, in my words

1. "With this plan every electric truck leaves full on all but [n] departures a year; your limit was 1 in 100. Hardest year: [year], the last one before the larger connection."
2. "Your 1.5 MW connection carries [n] electric trucks if charging is planned over the night; beyond that build [battery MWh], [solar MW] and ask for [MW] by [year]. Chargers: [n] x 50 kW, [n] x 100 kW."
3. "Investment [M€]; energy costs [€ per 100 km] against [€] with diesel; [n] values are still assumptions, among them your cost of a late truck."

For my board: trucks electric per year against what the yard can charge; the date by which the grid application must be filed; investment per stage; cost per km against diesel; what one evening without the grid does (trucks short next morning) and what covers it; the same with and without planned charging.

## 6. Ten questions for the assistant

| # | My question | A good answer needs to know |
|---|---|---|
| 1 | How many trucks can I charge on the connection I have? | Connection kW, energy per truck, stay time, way of charging; no computing by the assistant: it must point to the run |
| 2 | What is the difference between kW and kWh for my yard? | My trucks and stay time as the example |
| 3 | Do I need one charger per truck? | Bays, stay time, who can move trucks at night |
| 4 | Is 50 kW enough or do I need 400 kW? | Energy per truck, hours it stands, midday returns |
| 5 | Why does the plan want a battery? | Peak fee, connection limit, the run's hours at the limit |
| 6 | Enexis says no more capacity before 2032. What can I do until then? | Year the connection can grow, solar, battery, planned charging, a capped electric share |
| 7 | A driver comes back two hours late. Does the truck still leave full? | The arrival spread used; that single late trucks are or are not in the study (say which) |
| 8 | What happens in a power cut in the evening? | Grid outage figures and source; backup in the plan; trucks short next day |
| 9 | Where do I find my contracted power and monthly peak? | What a Dutch grid invoice shows; the fee per kW |
| 10 | Which numbers are guesses, and which matter most? | Source mark per value (charger cost "unsure", connection year "assumed", goal "assumed") |

## Skipped, and the risk

- No page was opened (part 1 excludes the drawing), so "no place" means not named in spec.md, not "missing on the page".
- Fees are another operator's 2025 sheet; charger failure rates, diesel saved, energy tax and depot-size charger cost in the research are missing or marked unsure.
- Every "(mine)" figure is unknown here; the driver break rule is from memory. src-loads says a Fraunhofer data file exists, while the research says none was found: not checked.
