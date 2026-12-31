# Island microgrid, Guided reader: head of municipal works on an island that runs on diesel sets

Read from current master (`wt-master`, 01dbd662b0, 31 December): `project_templates/eh_templates.py:1897-1974` (build_eh_microgrid), `eh_staged_hubs.py:54-61, 311-470`, the two folders `eh_microgrid/` and `eh_microgrid_staged/` (eh_template.json, solver_config.json, island_config.json, adequacy_stress_scenarios.json) and spec.md. "T:" means the template's value today. I give no figure of my own island: where the answer is mine, I say where I would read it.

## 1. Who I am

Head of municipal works. The power station, the water works and the harbour quay report to me; I answer to the council.
- **By heart:** my diesel sets (how many, size, age, running hours, which one is in overhaul), litres burned per month and per kWh from the fuel log, price per litre delivered, tank size and how many days it lasts, how often the tanker comes and when weather stops it, evening peak and night low from the station log, summer against winter (tourist season), which feeders I switch off first and in which order, who complains, what a blackout does to the hospital, the cold stores and the water pumps, land I may build on, what the council and the harbour authority permit.
- **Not known:** MWh prices, "LOLE", "N-1", "RoCoF", "grid-forming", "droop", short-circuit power, "p.u.", discount rate real against nominal, "dunkelflaute", why a battery can or cannot hold the island alone, what a "representative week" is.

## 2. The path for my site

| Step | Question in my words | My answer | Can't answer: default | "Why do you need this?" | Effect |
|---|---|---|---|---|---|
| 1 Place | Where is the island, where is the station? | pin on the map | none | Sun and wind hours come from the place | T: sun and wind are made-up shapes (wind mean 33 %), not from the place; yield of every new solar or wind unit |
| 2 Years | From when, until when, and in which years can I build? | first year, council's budget years | T: 2027, 2030, 2035, counted to 2045 (single version: 2030 for 15 years) | Each building year is sized for the load until the next one | number of stages, all money figures |
| 3 Site today | What stands there now? | my diesel sets: count, MW each, year built | T: 3 x 3 MW diesel **plus 12 MW solar, 6 MW wind, a 6 MW / 4 h battery**, a 10 MW cable to the hospital, a 20 MW sea cable that is switched off | Existing units cost nothing to build; only fuel and upkeep | the "today" the result is compared with |
| 3 | Is there a cable to the mainland? | no (or: yes, kV and MW) | T: 20 MW at 33 kV, always open, loses 3 % | Without it the island must carry itself every hour | with "no" the mainland price (T: 110 EUR/MWh) and mainland CO2 (T: 0.35 t/MWh) change nothing and must not be shown |
| 4 Needs | How much does the island draw at the evening peak and at night? | from the station log, in MW | T: homes 3.5 MW at night, 7.5 MW at 19:00 | Highest load sets how much must be able to run | size of everything |
| 4 | Which consumers must never go dark? | hospital, water pumps, harbour lights, telecom mast; MW each | T: one, "hospital", 1.5 MW, flat | They are served first when power is short | T: the hospital is shed last (5 % higher penalty); only one such group exists |
| 5 Growth | How much more in 5 and 10 years? | new houses, hotel beds, cold store, electric ferry, desalination | T: homes +20 % by 2030, +40 % by 2035; hospital +10 %, +20 % | The last year before the next building year is the hardest | stage sizes; T: load is flat inside a stage (spec GROWTH-PATH-1 item 5) |
| 6 Hour by hour | What does a normal day look like, and the worst week of the year? | station log by hour for a year, as a file | T: one week from 1 July repeated for the whole year; homes peak at 19:00 | Solar is there at noon, your peak is in the evening | battery hours, diesel hours, fuel |
| 7 What may be built | What am I allowed to build, how much of each, and where? | solar: which fields; wind: allowed or not, how many masts; battery: yes; more diesel: yes or no | T staged, per building year: diesel up to 8 MW, battery up to 10 MW with 4 h, solar up to 10 MW, wind up to 6 MW. T single: only diesel up to 12 MW and battery up to 15 MW | The cheapest mix is searched inside these limits | the whole answer; a "no" to wind is a real decision |
| 8 Prices | What does a litre of diesel cost at the tank, and how many litres per kWh? | both from my fuel log and invoices | T: 260 EUR per MWh of electricity, fuel and upkeep together, +2 % a year | Fuel is what the new units save | payback; T asks for EUR/MWh, a unit I don't use |
| 8 | What do new units cost? | I don't know | T: price list of the tool (defaults pack 2026-12-25, Danish Energy Agency figures); island surcharge for shipping and crane: none | Mainland prices are too low for an island | investment; missing surcharge flatters the result |
| 9 Reliability | How many hours a year may part of the island be dark? | hours a year, from the council's promise or last year's log | T: 3 hours a year, **for the hospital only**; the homes have no goal | Fewer hours means more spare units | spare diesel and battery; my question is about the town, T's goal is not |
| 9 | What does a dark hour cost the island? | spoiled fish, lost hotel nights, water not pumped: I can estimate per hour, not per MWh | T: 5,000 EUR per MWh not delivered | Weighs a blackout against money for spare units | how much reserve is worth it |
| 9 | How long must it run if no tanker comes? | days, from the worst winter I remember | T: 24 hours of fuel, 24 hours of running | Sets the tank or the battery and solar needed | T value is far below an island's tanker interval |
| 10 Outages | How often is a diesel set down unplanned, and how long does repair take with parts by ship? | per set, from the log | T: 5 % of the time, 48 h repair | Spare units are sized for it | number of sets; 48 h is a mainland figure |
| 10 | When is each set in planned overhaul? | weeks per year, which season | T: none entered | Overhaul in tourist season is the worst case | reserve |
| 10 | How long and how old is the cable to the hospital? | km, year laid | T: 1 km buried, 1.95 h a year out, 93 h repair (IEEE Gold Book 1991, via Bollen 1993) | A single cable can break the goal alone | T: above about 1.5 km the 3 h goal is missed by the cable alone |
| 10 | What are bad weeks here? | storm week without tanker, calm cloudy week, heat week | T: "Dunkelflaute" (sun and wind at 10 %, load +5 %, 0.4 times a year), "Heatwave" (load +25 %, 0.2 a year) | The plan must survive them | extra diesel kept |
| 11 Technical limits | none for me | - | T, all assumed: frequency 47.5 to 51.5 Hz, change at most 2 Hz/s at a sudden loss and 1 Hz/s after, one diesel set spare, diesel never below 30 % load, largest load switched at once 50 % of a set, battery settings (droop 2 %, staged 1.5 %), 10 minutes bridged, each battery keeps 60 s of full power back, 0.025 MW for losses, 10 % margin, 45 MVA short-circuit power, 20 MVA converters | Keeps lights steady when a set trips | a battery is added (T staged, measured 30 December: 6.00 + 5.05 + 2.13 MW); both versions now size the plan for these limits |
| 11 | What is the biggest thing that switches on at once? | the cold store compressor, the ferry charger, a feeder I reclose: kW | T: half a diesel set | A big step can stall the sets | battery size |
| 12 CO2 | Does the council have a target year, or a price on CO2? | target and year | T: no limit, no price; diesel 0.27 t per MWh of fuel, sets at 35 % efficiency, so about 0.77 t per MWh of electricity (my arithmetic) | Limits how much diesel may still run | more solar, wind, battery |
| 13 Money | Who pays, loan or own money, what interest, any grant? | council loan rate, grant share | T: 7 % a year, no loan, no grant, prices +2 % a year, German company tax with trade tax 400 % | Sets what a saved litre in 2040 is worth today | payback and yearly cost; a municipal works pays no German trade tax |
| 14 Check | What did I leave as the tool's value? | read, accept | - | - | count of assumed values |

**Inputs that change the result and have no question in the path today:** order of feeders to switch off (only "hospital first"); several must-run consumers; tank size and tanker interval; island surcharge on prices; one week standing for the year (and which week); what the plan is compared with (T: island as it stands today, no mainland); the 35 % efficiency of my old sets (a new unit's figure, used for them too; it sets fuel and CO2 but not the 260 EUR, so my litres per kWh has two homes); loss on the hospital cable (T single 2 %, staged 0 %); battery hours fixed at 4; battery loses 6 % each way; solar loses 0.5 % a year; inverter of a new battery re-bought after 10 years; sea cable ramp 2 MW/min and oscillation 1 % (no effect while the cable is open, yet listed); tax country; year of the prices (2025 EUR).

## 3. Decisions that are mine

1. **What may go dark, and in which order.** Hospital and water never, homes by feeder in turns: each group kept safe costs spare units; each group I allow to rotate saves them.
2. **How many dark hours a year.** 3 h, 10 h or what I have today: a stricter goal buys one more set or more battery.
3. **Days without a tanker.** 1 day (T), a week or a month: more days means a larger tank or more solar and battery, and it is the reason the council would pay at all.
4. **Keep, overhaul or scrap each old set, and when.** Scrapping early saves upkeep and forces new units sooner. (T: old sets live for ever and cost nothing; I can't decide this today.)
5. **Wind, yes or no.** Without wind the nights are diesel or a much larger battery.
6. **Land.** The fields I name cap the solar; less land means more fuel for ever.
7. **Growth in steps.** Build once for 2035 (cheaper per MW, idle for years) or in three steps (less idle, three building sites).
8. **Diesel off or always one running.** Nights on battery alone save the most fuel and ask most of the battery; one set always running is what my operators trust.
9. **Goal.** Lowest cost, least fuel, or a target year without diesel: each gives a different mix and bill.
10. **Budget per building year.** A cap moves solar and battery to later years and keeps fuel bills high until then.

## 4. What the site consists of

- **Power station:** the diesel sets, each drawn as one unit with its MW and year; fuel tanks with days of fuel; the 11 kV station busbar. T has no tank and no step-up transformers.
- **Feeders:** town, harbour, hotels, water works, hospital, each a line from the station with its own switch. T: one "residential" load directly on the busbar and one hospital cable; no town network at all.
- **New units:** solar field, wind masts, battery container beside the station, each where I said land is free.
- **Map:** the whole island with coast, station, town, harbour; sea cable only if I have one.
- **Would look wrong:** a sea cable and a mainland on an island that has none; solar, wind and a battery I don't own shown as "existing"; the word "residential" for a load that includes hotels and the harbour; "site" and "campus boundary" for an island; halls, racks or "IT load" anywhere; a "grid connection" card; MW for diesel sets I know in kVA; one hospital at 1.5 MW flat (a small island has a clinic); equipment prices in EUR when I pay in another currency.

## 5. First three lines of the result, in my words

1. "With this plan the island is dark at most X hours a year; the worst year is 2034, the evening peak in the tourist season." (T goal 3 h.)
2. "You burn Y litres less a year than today, Z % of today's fuel; the tanker comes N times instead of M." (T gives MWh and EUR, not litres or tanker calls.)
3. "It costs A to build in 2027, B in 2030, C in 2035, and pays itself back in D years against running on as today." (T staged example: +41.6 M EUR value over the period, before tax, demo data.)

**For the council:** one picture of the island with the new units by year; fuel and cost per year against "carry on as today"; dark hours today and after; what happens in a storm week without tanker; how many values are still the tool's guesses and which three matter most; the price per kWh for the households, which the tool does not give today.

## 6. Ten questions to the assistant

| Question | What a good answer needs to know |
|---|---|
| I have no sea cable. How do I remove it? | that T's cable is open and carries nothing; that removing it changes no figure |
| I only have diesel. Why does the picture show solar and a battery? | T's existing units; how to delete them; that "today" in the comparison then changes |
| I know litres and price per litre. What do I type for EUR per MWh? | litres per kWh from my log, the conversion, that upkeep is inside T's 260 |
| Can the battery keep the lights on with all diesels off? | the battery's settings in T, the frequency check result (T: passes in all hours of the example week, the single version narrowly, 0.996 of 1 Hz allowed) |
| What if the tanker is three weeks late? | fuel days (T 24 h), that no tank is modelled, which bad-week case comes closest |
| Why 3 hours a year? What do other islands accept? | the source of T's 3 h (assumed), a sourced range or "unknown" |
| Why does it still build a new diesel set? | the one-set-spare rule, the bad weeks, the evening peak, by year |
| Which of my old sets should go first? | that T cannot retire a unit yet (spec LEGACY-1: missing in the engines) |
| What does the 2 Hz per second mean for me, and may I leave it? | plain words; that it is a demo value, not from a rule book; that yes, I may leave it |
| What does this do to the tariff I charge households? | that T has no tariff or sales to customers; which figures exist instead |

## 7. Where this reader needs other questions or words than the campus reader of the same template

Same file opens for both; these parts cannot be one text: "sea cable" (island) against "utility feeder" (campus), and for me it is absent, for the campus it is the normal supply; "island" as a place against "islanding" as an event; "homes, harbour, hotels" against "buildings"; fuel by tanker against fuel by road; council, grant and household tariff against board and utility bill; "today" means diesel only for me. The template's own start (solar, wind and battery already there, cable open, compared with "island as it stands today") fits a third site, an island already half converted, and neither of us.
