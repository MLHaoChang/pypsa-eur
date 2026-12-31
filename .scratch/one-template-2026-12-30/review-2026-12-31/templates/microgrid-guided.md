# Microgrid with islanding, Guided reader: operations manager of a hospital campus with its own supply

Read from current master (`wt-master`, 01dbd662b0, 31 December): `project_templates/eh_templates.py:1897-1974` (build_eh_microgrid), `eh_staged_hubs.py:54-61, 311-470`, `eh_site.py:373-380` (island scenarios of "your own site"), the folders `eh_microgrid/` and `eh_microgrid_staged/`, `services/adequacy/archetypes.py:328-340` and spec.md. "T:" means the template's value today. I give no figure of my own campus: where the answer is mine, I say where I would read it. Industry facts name their source.

## 1. Who I am

Operations (facilities) manager of a hospital or university campus fed by the public grid, with emergency generators, some rooftop solar and perhaps a combined heat and power unit. I answer to the board and to the safety authority.
- **By heart:** which buildings and wards are life-critical and which can wait; the monthly generator test and its log; changeover times I must prove (NFPA 110 "Type 10": emergency power within 10 seconds; IEC 60364-7-710: 0.5 s for operating-theatre lights, 15 s for the rest of the safety supply); days of fuel I must hold (the Joint Commission asks US hospitals for a 96-hour plan); the utility bill with its peak charge; the contracted kVA; every outage of the last years with date and length; the building programme; roof and car-park areas; the noise and exhaust permit; that the hospital also needs steam, heat and cooling.
- **Not known:** "LOLE", "N-1", "RoCoF", "grid-forming", "droop", short-circuit power, "p.u.", "seamless" against "bridged" islanding, why solar switches off when the grid is lost, discount rate real against nominal, "dunkelflaute".

## 2. The path for my site

| Step | Question in my words | My answer | Can't answer: default | "Why do you need this?" | Effect |
|---|---|---|---|---|---|
| 1 Place | Where is the campus? | address | none | Sun, wind and outside temperature come from the place | T: made-up sun and wind shapes, not from the place |
| 2 Years | From when, until when, and when do new buildings open? | opening years of the building programme | T: 2027, 2030, 2035, counted to 2045 (single version: 2030, 15 years) | Each building year is sized for the load until the next | stages and money |
| 3 Site today | What feeds the campus? | utility feeders: how many, kV, contracted MW or kVA | T: **one** 20 MW cable at 33 kV, **always switched off**, 3 % loss | The grid is your first supply; its size caps what you can draw | T studies the campus as if it never had a grid: wrong for me in every figure |
| 3 | What do you own? | generators (count, kVA, year), rooftop solar, CHP, UPS per building | T: 3 x 3 MW diesel, 12 MW solar, 6 MW wind, 6 MW / 4 h battery, 10 MW cable to "hospital" | Existing units cost nothing to build | starting point and comparison |
| 4 Needs | Highest and lowest load of the campus? | from the utility's meter data, MW | T: "residential" 3.5 to 7.5 MW, peak 19:00 | Sets what must be able to run | size of everything |
| 4 | Which part must never lose power, and how much is it? | life-safety and critical circuits, MW (NFPA 99 names three branches: life safety, critical, equipment) | T: one group "hospital", 1.5 MW flat, on its own cable | Served first when the grid is gone | T: only two classes, critical and the rest |
| 4 | Heat, steam and cooling? | boiler house and chillers, MW of heat | T: none (spec lists heat as "often added") | A CHP unit makes power and heat together | T leaves the half of my energy bill that is heat out |
| 5 Growth | What is added by when? | new ward block, new MRI, electric boilers, car chargers | T: rest +20 % by 2030, +40 % by 2035; hospital +10 %, +20 % | The last year before the next building year is the hardest | stage sizes; T: flat inside a stage |
| 6 Hour by hour | A normal working day, a weekend, the hottest week? | a year of 15-minute meter data as a file | T: one week from 1 July stands for the year; peak at 19:00 | Solar and your load must meet by hour | T's evening peak is a town's; a campus peaks at midday on working days, so solar is undervalued |
| 7 What may be built | What may I build and where? | solar on which roofs and car parks (MW from area); battery: where; more generators: permit; wind: no | T staged, per building year: diesel up to 8 MW, battery up to 10 MW / 4 h, solar up to 10 MW, wind up to 6 MW. T single: diesel up to 12 MW, battery up to 15 MW | The cheapest mix is searched inside these limits | the whole answer |
| 8 Prices | What do you pay the utility? | energy price, peak charge per kW, standing charge, from the bill | T: **no tariff at all**; mainland supply 110 EUR/MWh, unused because the cable is open | Solar and battery earn by cutting this bill | T has nothing for them to save except diesel |
| 8 | What does generator fuel cost? | price per litre, litres per test hour | T: 260 EUR per MWh of electricity, +2 % a year | Matters only in the hours you run on your own | small for me, the main item for an island |
| 8 | May you sell to the grid? | yes or no, price | T: no export | Surplus solar is worth this | payback of solar |
| 9 Reliability | How long may the non-critical buildings be without power per year? | hours a year | T: 3 h a year for the critical load only; the rest has no goal | Fewer hours cost more spare units | reserve size |
| 9 | How long may the critical part be interrupted at the moment the grid fails? | 0 s, 0.5 s, 10 s or 15 s by circuit (sources above) | T: "seamless", no interruption, one battery holds it; 10 minutes bridged; diesel start 10 s, synchronise 5 s | "No break" needs a battery or UPS that carries the campus instantly; "10 seconds" needs only generators | battery size and cost; the largest single choice on my page |
| 9 | How long must the campus run alone? | hours or days, from my licence | T: 24 h running, 24 h of fuel | Sets the fuel store or the solar and battery | T is a quarter of the 96 h a US hospital plans for |
| 9 | What does an hour without power cost? | cancelled operations, spoiled stock: per hour and per event | T: 5,000 EUR per MWh | Weighs outage against spare units | reserve worth buying |
| 10 Outages | How often does the utility fail here, and for how long? | my outage log: dates and durations | T: nothing; the cable never fails because it is never on | The whole case for own supply rests on this | number and size of backup units |
| 10 | How often does a generator fail to start or run? | test log | T: out 5 % of the time, 48 h repair | Decides how many spare sets | reserve; "fails to start" has no field in T |
| 10 | Length and age of the cable to the critical building? | km, year | T: 1 km buried, 1.95 h a year out, 93 h repair (IEEE Gold Book 1991, via Bollen 1993) | One cable alone can break the goal | T: above about 1.5 km the 3 h goal is missed; I would have two feeds |
| 10 | Bad weeks? | heat wave with all chillers on; a storm that takes the grid for days | T: "Dunkelflaute" (sun and wind 10 %, load +5 %, 0.4 a year), "Heatwave" (load +25 %, 0.2 a year) | The plan must survive them | reserve |
| 11 Technical limits | none for me | - | T, all assumed: 47.5 to 51.5 Hz, 2 Hz/s at the moment of separation and 1 Hz/s after, one generator spare, generator not below 30 %, largest step 50 % of a set, battery settings, each battery keeps 60 s of full power back, 0.025 MW for losses, 10 % margin, 45 MVA short-circuit power, 20 MVA converters; towards the utility: 2 MW per minute, 1 % oscillation | Medical equipment and lifts need steady supply | battery size; T states that the moment the grid opens is not judged, because the cable is open in every hour: the one event I care about is not checked |
| 11 | Largest machine that starts at once? | chiller or MRI, kW | T: half a generator | A big start can stall the generators | battery or one more set |
| 12 CO2 | Target and year of the organisation? | from the sustainability plan | T: no limit, no price; diesel 0.27 t per MWh of fuel at 35 % efficiency (about 0.77 t per MWh of electricity, my arithmetic), grid 0.35 t/MWh, unused | Limits generator hours and bought power | solar, battery |
| 13 Money | Budget per year, interest, payback the board accepts? | from finance | T: 7 %, no loan, +2 % a year, German company tax, trade tax 400 % | Values later savings today | payback; a public hospital pays no such tax |
| 14 Check | What did I leave as the tool's value? | read, accept | - | - | count of assumed values |

**Inputs that change the result and have no question in the path today:** grid on or off in normal running (T: off, set by the "off_grid" site type, which closes the connection); the utility tariff; the kind of changeover (T: fixed to "no break"; "your own site" offers bridged by UPS and no break as a choice, this template none); restart from black; more than two classes of load; fuel store; heat and cooling; the week that stands for the year; what the plan is compared with (T: "the island as it stands today, no grid", for me it must be "the utility bill as today"); the goal for the non-critical load (none); the 35 % efficiency of the old generators; loss on the critical cable (2 % single, 0 % staged); battery hours fixed at 4 and 6 % loss each way; solar ageing 0.5 % a year; battery inverter re-bought after 10 years; tax country; year of prices (2025 EUR).

## 3. Decisions that are mine

1. **Which buildings ride through, which wait 10 seconds, which stay dark.** Each MW moved to "no break" adds battery; each MW moved to "dark until the grid returns" removes a generator.
2. **Break or no break at the moment the grid fails.** No break: a battery sized for the whole critical load at once; 10 seconds: the generators I have are enough.
3. **How long alone.** 24 h, 96 h or a week: more fuel store or more solar and battery.
4. **Dark hours a year for the rest.** Stricter means more spare sets.
5. **Old generators: keep, replace, when.** (T cannot retire a unit; they live for ever at no cost.)
6. **Roofs and car parks for solar.** The area caps the saving on the bill.
7. **Run my own units in normal days to cut the peak charge, or keep them for emergencies only.** Running them saves on the bill and uses engine hours and permit hours.
8. **Growth in steps** with the building programme: build once or with each new block.
9. **Goal:** lowest bill, lowest CO2, or longest time alone: three different mixes.
10. **Budget per year.**

## 4. What the site consists of

- **Utility side:** two feeders from the utility substation, the intake switchboard, transformers from 10 to 20 kV down to 400 V. T: one cable, 33 kV to 11 kV with no transformer drawn, nothing at 400 V.
- **Inside:** a ring or radial cables to each building; in each critical building a normal board and an emergency board with a transfer switch and a UPS. T: one busbar "island", one busbar "hospital", no transfer switch, no UPS.
- **Own supply:** generator house with fuel tank, rooftop solar per building, battery room, CHP and boiler house with heat pipes.
- **Map and plan:** campus boundary, buildings by name, generator house, roofs with solar.
- **Would look wrong:** the words "island", "mainland", "subsea tie", "residential"; sea on the map; a wind farm inside a campus; a grid feeder drawn open; 12 MW of ground solar on a hospital site; the hospital as one small box beside a larger "residential" box when the hospital is the campus; halls or racks; no heat anywhere.

## 5. First three lines of the result, in my words

1. "When the utility fails, the critical buildings see no break and the campus runs alone for X hours; the rest is dark at most Y hours a year, worst in 2034 in a heat week."
2. "The plan costs A in 2027, B in 2030, C in 2035."
3. "The utility bill falls by D a year and CO2 by E %; payback in F years against carrying on as today." (T cannot say this line: no tariff, grid off.)

**For the board:** the campus picture with new units by year; proof for the authority (changeover time, hours alone, one generator spare, each with passed or failed); bill before and after; what a three-day grid outage looks like hour by hour; count of the tool's guesses and the three that matter most.

## 6. Ten questions to the assistant

| Question | What a good answer needs to know |
|---|---|
| My campus is on the grid. Why is the feeder shown open? | that T is an off-grid study with the connection closed, and how to switch it on |
| Where do I enter my utility bill? | that T has no tariff; where the tariff input is in the tool |
| Will the lights flicker when the grid fails? | the changeover kind in use (T: no break), the battery that holds it, the frequency check result |
| Is 10 seconds allowed for my operating theatres? | my country's rule (IEC 60364-7-710, NFPA 110); it must say it is not a legal opinion |
| How many days of fuel does the plan assume? | T: 24 h, that no tank is modelled |
| Why does it want a battery when I have generators? | no-break changeover, the start time of 10 s, the largest motor start |
| Can the solar keep running when the grid is down? | the battery's role in T's island settings, the frequency check (T: passes in all hours of the example week) |
| What if two generators fail the monthly test? | T's 5 % outage, the one-spare rule, the result with two out |
| Can I add the boiler house and the CHP? | that heat is "often added" in spec, whether the engine has it today |
| Which of the tool's guesses should I replace first? | the assumed values ranked by effect on my result, or "not calculated" |

## 7. Where one template does not serve both readers

| Point | Campus or hospital | Island (island-guided.md) | One template? |
|---|---|---|---|
| Grid | normal supply, fails sometimes | none, or a cable that is not used | No: T hard-codes "open". Needs one question in step 3, "Is there a grid supply in normal running?", and the campus then needs tariff, grid outages and export |
| Islanding | an event: break or no break, restart, resynchronise | the permanent state | No: the changeover question exists only for the campus; T fixes "seamless" for both |
| Main money | utility bill saved, outage avoided | litres of diesel saved | Different question and unit in step 8, different second result line |
| Compared with | bill as today | diesel as today | T has only the second |
| Words | campus, buildings, utility feeder, critical wards | island, town, harbour, sea cable, tanker | Every label that says island, mainland, subsea or residential must come from the template's word list, two lists |
| Loads | several priority classes by regulation, midday peak | feeders shed in turn, evening peak, tourist season | Same input, different default shape and names |
| Time alone | hours, set by licence (24 to 96 h) | weeks, set by the tanker | Same field, other default and unit (hours against days) |
| Heat | steam, heating, cooling, CHP | usually none; drinking water instead | Different "often added" list |
| Site picture | transformers, building boards, transfer switches | power station, tanks, feeders | Different drawing |
| Owner and tax | board, hospital budget | council, grant, household tariff | Different step 13 defaults |

In plain words: `eh_microgrid` is an island template. For the campus it is closer to "your own site" with a hospital type (spec CARRIER-FLEX-1 table) plus an islanding goal. Serving both from one card needs two starting data sets under it, chosen by the first question, not one set with other labels.
