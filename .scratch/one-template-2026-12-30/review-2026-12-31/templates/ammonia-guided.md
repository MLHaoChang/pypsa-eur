# Ammonia plant, Guided reader (part 1)
Template: `eh_ammonia_staged` (code `project_templates/eh_ammonia.py`, built on `eh_h2_hub_staged`). Checked against current master (01dbd662b0, 31 December); `eh_ammonia.py` is unchanged there. Figures are the template's unless a source is named. "Unknown" means I found no value.

## 1. Who I am
Plant manager of a green ammonia plant: electrolysers, hydrogen buffer, synthesis loop, ammonia tank, loading.
- By heart: tonnes per day and per contract year, loop turndown, how long a warm restart takes and what a cold one does to the catalyst, tank level limits, loading days, purity and water content of the product, the penalty clause, maintenance turnarounds, what I pay for bought-in ammonia, my safety permit.
- Not: MW of anything except my main drives, MWh of ammonia (I think in tonnes), short-circuit power, reserve, "representative week", discount rate versus WACC, grid tariff structure, reliability indices.

## 2. My path through the steps
Format: question in my words / my answer / template default / Why do you need this? / effect.

**1 Place.** Where is the plant? / My site address. / Template has no place (coordinates 0, 0); prices, tariff and tax are German. / "Wind, sun and power prices depend on the place." / Changes wind and solar yield, so the hours the loop can run on cheap power.

**2 Years.** From when to when do you plan, and in which years does something change? / 2027, 2030, 2035, to 2045 (my contract steps). / Same; each stage stands for 3, 5 and 10 years. / "A stage is a year in which your delivery or your equipment changes." / Each stage gets its own build list.

**3 Site today.** What stands on site today? / What I can answer: synthesis loop 160 t/d; ammonia tank 50 t; electrolysers 30 MW (I would say 612 kg H2/h); no hydrogen tank; wind 210 MW, solar 140 MW, battery 20 MW for 2 h; grid connection 200 MW at 220 kV, plant bar at 110 kV. / As listed. / "What is there costs nothing more; only new units are investment." / A larger tank today means fewer stops and less bought ammonia.
 - Cannot answer: short-circuit power (5,000 MVA at the connection, 900 MVA at the plant bar, assumed), connection losses (0), converter share 180 MVA. Must stay defaults with source.
 - "Other site load 40 MW, around the clock, plus or minus 1.5 MW": the template calls it "process load" and marks it critical. I do not know what it is in my plant. It must be named (utilities, air separation, cooling, a neighbour?) or I will set it to my own figure.

**4 Needs and products.** What do you deliver, how much, to whom? / Ammonia, 50 t/d in 2027. / 50 t/d, flat every hour. / "The plant is sized to deliver this." / Drives everything.
 - Missing question: how does it leave? I load rail cars or trucks on set days, or a ship lot; the template delivers the same amount every hour. With lots, the tank must hold a whole lot. No place today.
 - Recipe, shown not asked: hydrogen 5.93 MWh per t = 178 kg per t (chemistry gives 176.5 kg); electricity for loop and compressors 1.278 MWh/t; ammonia 5.166 MWh/t so that tonnes can be shown. Air separation (0.33 MWh/t, from the template's own note) is NOT included: say so on the page, or add it; it raises the loop's electricity by 26 %.

**5 Growth.** How does the delivery grow? / 50, 100, 150 t/d in 2027, 2030, 2035. / Same. / "Later stages need more electrolysers and tank." / Stage 2030 needs more hydrogen than today's 30 MW can make (30 MW gives about 83 t/d of ammonia at the template's 68 %).
 - The loop stays 160 t/d in all years (7 % above the last delivery). I must be told that it cannot be made larger by the calculation, and be able to enter a second loop or a revamp year myself.

**6 Hour by hour.** When is power cheap, when does the wind blow? / I only know my delivery is steady and my loading days. / One synthetic week repeated: power price 60 to 95 EUR/MWh with an evening peak, wind and sun generated. / "The loop and the electrolysers follow cheap hours; the tanks bridge the rest." / Decides stops per week (template's own run: 2027 loop on 130 of 168 h, stops of 28 h and 10 h).
 - I want to see the loop's load and the tank level over the week, in t/h and t, not the price curve first.

**7 What may be built.** What may be added, and how much at most? / Electrolysers, ammonia tank, hydrogen buffer, wind, solar, battery; my limits come from plot and permit (see 3). / Per stage: electrolysers up to 40 MW, wind up to 150 MW, solar up to 80 MW, battery up to 80 MW for 4 h; ammonia tank up to 6,000 MWh (about 1,160 t); hydrogen tank up to 10,000 MWh (about 300 t). / "The calculation picks the cheapest mix within these limits." / A low tank limit forces more electrolysers or more bought ammonia.
 - Loop behaviour, here on its card: smallest load 40 % (2.67 t/h); once on, at least 24 h; after a stop, at least 8 h until it makes product again; load change at most 20 % per hour. All four are synthetic. These ARE my knowledge: ask them as plain questions.
 - Electrolyser 68 % (= 49 kWh per kg) is the template's own; its price list says 62 % (= 54 kWh/kg). I would enter my supplier's kWh/kg. No smallest load, no standby power, no stack ageing or stack change for the electrolyser: not in the template.

**8 Prices and contracts.** What does bought ammonia cost, what is the penalty, what do you pay for power? / My contract figures. / Bought grey ammonia 97 EUR/MWh = 501 EUR/t, plus its CO2 (2.0 t CO2 per t): 661 EUR/t in 2027, 739 EUR/t from 2030. Penalty for tonnes not delivered 800 EUR/t (must be above the buy price). Grid fee 25 EUR/MWh from 08 to 20 h, else 15. / "If making a tonne costs more than buying it, the plan buys it." / Sets how much tank and electrolyser is worth building. Show these in EUR/t, never EUR/MWh.
 - Missing: may I buy at all (does my customer accept grey product)? A switch "bought ammonia allowed: yes/no, at most x t per year" has no place. Value of a delivered tonne (97 EUR/MWh, assumed equal to the buy price): my sales price has no place of its own. Start and stop cost of the loop are fixed at 0.

**9 Reliability.** How much of the contract must arrive, and how late may it be? / 99 % of the year's tonnes, shortfalls made up within a month (my guess of a usual clause, not a template value). / 99 % of the contracted yearly amount of ammonia (`site.goals`, "the app's default", assumed until I set it); a missed amount may arrive up to 720 h (one month) late, from production only (engine default, `product_system.MAKE_UP_HOURS`; the template's goal itself carries no make-up days). The tank may bridge. A value of 5,000 EUR/MWh for electricity not served is set as well. / "The plan is checked against this share." / The goal is there; the product's unit is still "MWh" in the template (`SITE_PRODUCTS`), so it must be shown in tonnes. Both the 99 % and the month must be asked as my contract's clause, not shown as a setting.

**10 Outages and maintenance.** How often does something fail, how long is the repair? / Loop: my own record; turnaround every few years, weeks long. / Grid out 0.2 % of the time (17.5 h a year), 12 h per event, assumed. Electrolyser out 4 %, 48 h. Loop: still NO failure data and no turnaround (no value on the unit, and no default for its kind in the app's list); the delivery check then treats it as a unit that never fails and can name it as such in the result. Ammonia tank, hydrogen tank: none either. Batteries: the app's default for their kind, 2 % and 24 h. One stress case: a week with 35 % of normal wind and sun, once a year. / "A stop longer than the tank covers costs bought tonnes or penalty." / The loop never fails in the model, which flatters the 99 %: ask me "how many days a year is the loop down unplanned, and how long is a repair?"

**11 Technical limits.** Asks nothing I know. Defaults with source: ramp of the connection 20 MW per minute (assumed), power swing at most 1 % (assumed), island running off; island data assumes batteries carry the 40 MW load for 1 h. The one question for me: "Must the plant keep running when the grid is gone, and what must stay on?" / Safe shutdown loads only; I would name them in MW. No place for that list today.

**12 CO2.** What does a tonne of CO2 cost; must the product be certified green? / Unknown to me as a price path. / 80 EUR/t from 2027, 120 from 2030 (synthetic, 2020 money), charged on bought ammonia only; grid power carries no CO2. / "It makes bought ammonia dearer." / Missing: a limit on grid power per tonne for a green certificate (hourly matching rules); without it the plan may call grid-made ammonia green.

**13 Money.** What return do you need, and is there a budget per stage? / Board figure; I ask finance. / 7 % nominal (4.9 % real), inflation 2 %, all own money, German tax as a stand-in, case to 2045, compared with buying all ammonia grey. / "Decides whether a tank today beats buying tonnes later." / Budget per stage: no value in the template.

**14 Check.** Lists every step with its value and "x assumed". For me the list must be in t, t/d, kg/h, h, EUR/t.

**Inputs that change the result and have no clear place for me:** loop size fixed and not extendable; loop state at the start of the week (stopped, free to start); tanks must end each week at the level they started; week stands for the whole year (no season, no turnaround month); the yearly gap of the simplified on/off calculation (template note: 3.49 M EUR a year in 2030); wind and solar fleet scaled 1.75 times the hydrogen hub's; start and stop cost 0; product value; stress case.

## 3. Decisions that are mine
- **May the loop stop?** Never (hot standby at minimum load, needs a hydrogen buffer or grid power) / yes, restart 8 h / only planned. Consequence: "never" buys hydrogen tank and grid power; "yes" buys ammonia tank.
- **How long may it stand?** 8 h warm; beyond x h it is a cold restart (days, catalyst stress): the template has one restart time only.
- **What does a missed tonne cost?** Buy grey at 661 to 739 EUR/t, or pay 800 EUR/t, or lose the customer (not priced).
- **Growth in steps:** 50, 100, 150 t/d; or hold at 100. Each step adds electrolysers; the third nearly fills the loop.
- **What is on site today:** especially tank size (50 t covers one day in 2027, 8 h in 2035).
- **Limits of space and permit:** ammonia inventory against Seveso III (Directive 2012/18/EU, Annex I: anhydrous ammonia 50 t lower, 200 t upper tier; hydrogen 5 t and 50 t). The template's 50 t tank sits on the lower threshold; its 1,160 t and 300 t hydrogen limits are upper tier. My choice: stay below 200 t, or accept upper tier.
- **Goal:** cheapest tonne / all tonnes green / never miss a delivery. Each gives a different tank.

## 4. What the site consists of
Grid connection 220 kV, transformer to 110 kV plant bar; wind and solar; battery; electrolyser hall with rectifiers and water treatment; hydrogen buffer (pressure vessels); air separation; synthesis loop with compressors; refrigerated ammonia tank with flare; loading station; cooling; control room.
- Diagram: power side on electrical bars; then a hydrogen pipe and an ammonia pipe, drawn as pipes, not busbars, with t/h on them. Tanks show level in t.
- Wrong to me: the loop hanging on a busbar as "link"; ammonia in MWh; a fuel cell or hydrogen sales (removed in this template); a ship or quay (spec: inland plant); a 300 t hydrogen tank drawn as one small vessel; no nitrogen supply; halls and racks; a tank inside the electrolyser hall; no safety distance around the ammonia tank on plan and map.

## 5. First three lines of the result, and my board slide
1. "Your plant delivers x % of the contracted tonnes, goal 99 %; with late tonnes within a month x %; worst year 2030" (figures unknown until run).
2. "To do so, build by 2030: x MW electrolysers, an ammonia tank of x t, a hydrogen buffer of x t; investment x M EUR."
3. "A tonne costs x EUR to make against 661 to 739 EUR bought; the loop stops x times a week, x t are bought."
Board: cost per tonne by stage against grey, investment by stage, tonnes delivered against contract, bought tonnes, tank size against permit tier, and how many values are still assumed.

## 6. Ten questions for the assistant (and what it must know)
1. Why does the loop stop twice a week in 2027? (minimum load 2.67 t/h against delivery 2.08 t/h, tank 50 t, price curve)
2. What if my restart takes 24 h, not 8? (min down time, a re-run)
3. How big must the tank be so that I never buy ammonia? (buy price, tank cost, limits)
4. Is air separation in the power demand? (no; 0.33 MWh/t, the ledger note)
5. What is the 40 MW "process load"? (template origin; that I can change it)
6. Why 49 kWh/kg; my supplier says 54? (0.68 against the price list's 0.62; where to change)
7. Does a 1,160 t tank change my permit? (it must say: not judged by the tool; name the Seveso thresholds as a source)
8. What happens in a week with little wind? (stress case 35 %, once a year)
9. Can I add a second loop in 2035? (loop is fixed; how to add a unit)
10. Is my ammonia "green" with this much grid power? (grid CO2 not set, no hourly rule; honest "not checked")
