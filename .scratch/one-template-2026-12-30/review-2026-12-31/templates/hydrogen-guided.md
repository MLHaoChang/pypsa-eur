# Hydrogen plant that supplies customers, Guided reader (part 1)
Templates: `eh_h2_hub` (one year) and `eh_h2_hub_staged` (2027, 2030, 2035), code `eh_templates.py` (`build_eh_h2_hub`) and `eh_staged_hubs.py`. Checked against current master (01dbd662b0, 31 December): the hydrogen builders are unchanged there; new is the delivery goal. Figures are the templates' unless a source is named. I convert MW of hydrogen with 33.33 kWh/kg (the template's value). "Unknown" means I found no value.

## 1. Who I am
Manager of an electrolysis plant that sells hydrogen to industrial customers by pipeline or trailer.
- By heart: kg per hour and tonnes per day per customer, purity and delivery pressure, kWh per kg of my stacks, turndown and standby, stack life, storage pressure and tonnes, trailer slots, take-or-pay and penalty clauses, what grey hydrogen costs my customers.
- Not: MW of hydrogen (I think in kg/h), short-circuit power, reserve, island running, "representative week", tariff structure, reliability indices.

## 2. My path through the steps
Format: question in my words / my answer / template default / Why do you need this? / effect.

**1 Place.** Where is the plant? / My address. / No place in the template (coordinates 0, 0); prices, tariff, tax German. / "Wind, sun and power prices depend on the place." / Changes green hours and cost per kg.

**2 Years.** From when to when, and when does something change? / 2027, 2030, 2035, to 2045. / Staged: same, stages stand for 3, 5 and 10 years. One-year template: 2030 only. / "A stage is a year in which demand or equipment changes." / One build list per stage. The two templates should be one choice here ("one year" or "in stages"), not two tiles.

**3 Site today.** What stands on site? / Electrolysers 30 MW (staged; 60 MW in the one-year template), that is 612 or 1,224 kg/h at 68 %; hydrogen store 2,000 MWh = 60 t; fuel cell 10 MW; wind 120 MW, solar 80 MW; battery 20 MW for 2 h; grid connection 200 MW at 220 kV, plant bar 110 kV. / As listed. / "What is there is paid for; only new units are investment." / More store today means fewer expensive hours.
 - Cannot answer: short-circuit power 5,000 MVA and 900 MVA, connection losses 0.5 % (one-year) or 0 (staged). Defaults with source.
 - "Other site load 40 MW, around the clock, plus or minus 1.5 MW", marked critical: the template does not say what it is. For me it must have a name (a customer's factory next door? my own compression?) or I cannot confirm it.
 - A 10 MW fuel cell at 50 %: I would not have one. I must be able to remove it without breaking anything.

**4 Needs and products.** What do you deliver, how much? / Hydrogen 750 kg/h = 18 t/d (one-year). / 25 MW of hydrogen, flat every hour. / "The plant is sized to deliver this." / Drives everything. Ask in kg/h or t/d; "25 MW" means nothing to me.
 - Missing, all without a place today: delivery pressure and purity (compression and drying power are not in the model); pipeline or trailers (trailers leave in lots, not flat); several customers with different contracts (one offtake only); oxygen and heat sold (spec names them as options); water supply.

**5 Growth.** How does demand grow? / 300, 540, 750 kg/h (7.2, 13, 18 t/d). / 10, 18, 25 MW in 2027, 2030, 2035. / "Later stages need more electrolysers." / Site peak 54.7, 66.5, 76.8 MW of power. Today's 30 MW covers 2027 (needs about 15 MW); 2030 needs about 26.5 MW, 2035 about 37 MW.

**6 Hour by hour.** When is power cheap, when is there wind? / I know my customers take steadily; weekend dips I would upload. / One synthetic week: power 60 to 95 EUR/MWh with an evening peak; wind and sun generated. / "Electrolysers run in cheap and windy hours; the store bridges the rest." / Decides running hours and cost per kg. Show electrolyser load in kg/h and store level in t.

**7 What may be built.** What may be added, how much at most? / Electrolysers, store, wind, solar, battery; limits from plot and permit. / Staged, per stage: electrolysers up to 40 MW, wind 150 MW, solar 80 MW, battery 80 MW for 4 h; fuel cell fixed at 10 MW; store fixed at 60 t (cannot grow!). One-year: wind up to 300 MW, solar 150 MW, battery 200 MW for 6 h, fuel cell 10 to 80 MW; electrolyser and store fixed. / "The calculation picks the cheapest mix." / Since the store cannot grow, the answer to low wind is always more grid power or more electrolysers. More store must be offered (the ammonia template has a hydrogen tank to size).
 - Electrolyser 68 % = 49 kWh/kg, the template's own; its price list says 62 % (template note). Not in the template: smallest load, standby power, cold start time, stack ageing, stack replacement year, compressor.

**8 Prices and contracts.** What do you pay for power, what does a kg sell for, what if you miss? / My contract figures. / Grid fee 25 EUR/MWh from 08 to 20 h, else 15 (synthetic). Grey hydrogen 2 EUR/kg with 10 kg CO2 per kg (synthetic), used only to compare "plant as it stands" with the plan. / "It tells whether making a kg beats buying it." / Sets the business case.
 - Missing: my sales price per kg; a penalty per kg not delivered; whether I may buy hydrogen in to cover a gap. The ammonia template has buy-in and penalty; hydrogen has neither, so a missed kg is priced like electricity not served: 5,000 EUR/MWh, about 167 EUR/kg (verified on master: the sizing adds one such slack per load, the hydrogen offtake included, `services/solver/assumptions.py`; a product value of its own, `lost_production_value`, would replace it but the hydrogen templates set none). Far from any contract.

**9 Reliability.** How much must arrive, how late may it be? / Pipeline customer: every hour, 99.x % of contract (mine to state). Trailer customer: by the day. / 99 % of the contracted yearly amount of hydrogen (`site.goals`, "the app's default", assumed until I set it); a missed amount may arrive up to 720 h (one month) late, from production only (engine default; the template's goal carries no make-up days). The store may bridge. / "The plan is checked against it." / The goal is there, in both templates. A month late is wrong for a pipeline customer (they need it in the hour): the make-up time must be my choice per customer, 0 h to a month. Unit in the template is still "MWh"; show kg or t.

**10 Outages and maintenance.** How often does it fail, how long to repair? / My own stack and compressor record. / Grid out 0.2 % (17.5 h a year), 12 h per event, assumed. Electrolyser out 4 %, 48 h. Fuel cell 5 %, 36 h. Batteries, standing and new: the app's default for their kind, 2 % and 24 h. Store, wind, solar: none (never fail in the delivery check). Stress case: a week at 35 % wind and sun, once a year. / "A stop longer than the store covers is hydrogen not delivered." / 60 t covers 80 h at 750 kg/h. Missing: planned stack change, yearly inspection of pressure vessels.

**11 Technical limits.** Nothing I know. Defaults with source: connection ramp 20 MW per minute, power swing at most 1 %, island running off (template note: switching it on for 1 h costs about 44 MW of battery in the one-year template, about 41 MW in the staged one). My one question: "What must keep running when the grid is gone?" / Safety systems and purge only, in MW. No place for that today; the model assumes the whole 40 MW.

**12 CO2.** What does CO2 cost; must my hydrogen be certified? / Certification rule yes, price path no. / 80 EUR/t from 2027, 120 from 2030, charged on grey hydrogen only; grid power carries no CO2 (not set). / "It makes grey hydrogen dearer." / Missing: share of grid power allowed per kg for a green certificate; the plan may use grid power freely.

**13 Money.** Return and budget? / I ask finance. / 7 % nominal (4.9 % real), inflation 2 %, own money only, German tax stand-in, to 2045; all units start 2030 in the one-year template. / "Decides whether to build now or later." / Budget per stage: no value.

**14 Check.** Every step with value and "x assumed", in kg/h, t, EUR/kg.

**Inputs that change the result and have no clear place for me:** store must end the week at its starting level; one week stands for the year; the fuel cell floor of 10 MW; store not extendable; candidate limits per stage; connection losses differ between the two templates (0.5 % and 0); value of electricity not served; stress case; the grey hydrogen comparison (price, CO2, 2 % a year).

## 3. Decisions that are mine
- **May delivery stop?** Never (pipeline to a process) / up to x h (customer has own buffer) / by the day (trailers). Consequence: "never" buys store and spare electrolyser; "by the day" lets the plant chase cheap hours.
- **How long?** 60 t gives 80 h at full demand; I choose the hours I must cover.
- **What does a missed kg cost?** Penalty per kg, or buy grey at 2 EUR/kg plus CO2, or lose the customer. No input today.
- **Growth in steps:** 300, 540, 750 kg/h, or sign the third customer later; each step adds about 11 MW of electrolysers.
- **What is on site today:** 30 or 60 MW, the store, whether the fuel cell exists at all.
- **Limits of space and permit:** hydrogen inventory against Seveso III (Directive 2012/18/EU, Annex I: 5 t lower, 50 t upper tier). The template's 60 t store is already upper tier. Stay below 50 t, or accept it.
- **Goal:** cheapest kg / all green / never miss. May the electrolysers follow the power price, or must they run steadily for stack life?

## 4. What the site consists of
Grid connection 220 kV, transformer to 110 kV; rectifier transformers; electrolyser hall in stacks or modules; water treatment; drying and purification; compressors; pressure store; fuel cell (template); pipeline metering station or trailer filling bays; wind, solar, battery; cooling.
- Diagram: electrical bars for power only; hydrogen as a pipe with kg/h; store level in t and bar; the customer at the end of the pipe by name.
- Wrong to me: hydrogen in MW or MWh; the store on a "busbar"; one electrolyser symbol for 60 MW (I have modules, and one failing is not all failing); a 60 t store drawn as one small tank (it is a field of vessels with safety distances); a ship or quay; halls and racks; no compressor; new electrolysers named "electrolyser_new_2030".

## 5. First three lines of the result, and my board slide
1. "Your plant delivers x % of contracted hydrogen; worst year 2035, x h short" (figure unknown until run).
2. "Build by 2030: x MW electrolysers, x MW wind; investment x M EUR."
3. "A kg costs x EUR against 2 EUR grey plus CO2; x % of the power is your own wind and sun."
Board: EUR/kg by stage against grey, investment by stage, delivered share per customer, share of own green power, store hours, permit tier, values still assumed.

## 6. Ten questions for the assistant (and what it must know)
1. How many kg/h is "25 MW"? (33.33 kWh/kg; the page's unit switch)
2. Why is nothing added to the store? (fixed at 60 t; how to allow more)
3. What is the 40 MW load, and can I delete it? (template origin)
4. What if my stacks need 54 kWh/kg? (efficiency 0.68, where to change, re-run)
5. Do I need the fuel cell? (10 MW fixed, 50 %; effect of removing it)
6. What does one more day of store cost and save? (tank price from the list, a calculated run, never a guess)
7. What happens if one electrolyser is out for 48 h? (4 %, 48 h; delivered share)
8. Can my hydrogen be sold as green with this grid share? (grid CO2 not set, no hourly rule: "not checked")
9. Why does 2030 need new electrolysers when I have 30 MW? (540 kg/h needs about 26.5 MW, plus low-wind hours)
10. What does a missed kg cost in this result? (no contract penalty in the template; the 5,000 EUR/MWh stand-in, about 167 EUR/kg, applies: say so)
