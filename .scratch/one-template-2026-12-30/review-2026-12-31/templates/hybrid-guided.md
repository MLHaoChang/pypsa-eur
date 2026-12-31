# Wind and solar with battery (`eh_ipp_hybrid`): the Guided reader

Read from current master (`wt-master`, 01dbd662b0, 31 December): `pypsa-gui/backend/project_templates/eh_ipp.py`, `eh_templates.py` (goals), `eh_ipp_hybrid/cases.json`, `business_case_presets/eh_ipp_hybrid.json`, `services/run_profiles.py`, `models/finance.py`; spec.md, functions.tsv. "Template" = the value the code ships. My own answers are those of one example developer, marked (mine); they are not facts.

## 1. Who I am

Project developer at an independent power producer. I take a site from land lease to financial close.

- **By heart:** hectares leased and what the lease costs; permit conditions (noise at night, bats, shadow, height); the connection offer (MW I may feed in, the voltage, the date, what the operator charges); the yield report (P50 and P90 in MWh a year, by an independent assessor); the PPA term sheet (price, share, years, what happens at negative prices); what lenders ask (debt service cover, tenor, reserve account); build cost per MW from my last tenders; COD and financial close.
- **Not:** how big a battery should be, in MW or in hours; what "2 h" means for money; why wind and solar together need less connection than their sum; grid studies (short circuit, reactive power, grid code); what a "capture rate", a "round trip" or a "throughput cost" is; how hourly prices are forecast.

## 2. My path through the Guided steps

Each row: my question → my answer → template value if I can't answer → "Why do you need this?" → effect.

| Step | Question in my words | My answer (mine) | Template value | Why | Effect on the result |
|---|---|---|---|---|---|
| 1 Place | Where is the site? | Pin on my leased land | no pin; weather made at 51.2 N, 10.4 E (assumed) | wind and sun differ by place | yield of both plants, so every euro |
| 1 Place | In which price zone do I sell? | Germany | DE-LU (assumed, follows the pin) | the hourly price comes from it | revenue, battery size |
| 1 Place | Which grid rules apply? | can't answer | chosen from a list (F05) | rules for feeding in | grid checks only |
| 2 Years | When does it start to produce (COD)? | 1 Jan 2030 | 2030 | one full year is calculated hour by hour | year of prices and weather |
| 2 Years | When do the banks sign (financial close)? | 2 years before COD | COD minus 2 years | money is spent before income | interest during building, return |
| 2 Years | Over how many years do I judge it? | 25 years | 25, to 2055 | length of the investment case | value, return |
| 3 Site today | What is there today? | nothing; a connection offer | no existing unit; all three new | existing units cost nothing more | investment |
| 3 Site today | How much may I feed in? | 70 MW at 110 kV | export 70 MW (assumed "from the connection offer") | above it, production is thrown away | lost energy, battery size |
| 3 Site today | How much may I draw from the grid? | can't say; offer names only own use | import 20 MW (assumed) | the battery may charge from the grid | battery income from price swings |
| 4 Needs and products | What do I sell, how much? | electricity; no own use | no load ("generation only") | nothing must be kept running here | no reliability goal applies |
| 4 Needs and products | How big is the wind farm? | 60 MW | 60 MW, fixed | sets the energy sold | everything |
| 4 Needs and products | How big is the solar plant? | 50 MWp of panels | 50 MWp; 41.7 MW at the inverter (panels 1.2 times the inverter) | midday peaks are cut at the inverter | solar energy, lost energy |
| 5 Growth | Will I add more later? | no | one year, no stages | later units need later years | none today (cannot be staged) |
| 6 Hour by hour | How much wind and sun, hour by hour? | upload the yield report's series | made by the program for the place, not measured | hours decide when the limit binds | energy, lost energy, battery |
| 7 What may be built | May the program add a battery, up to what size? | yes; up to my leased plot and the permit | 0 to 50 MW, always 2 hours | it picks the size that pays | battery MW, investment |
| 7 What may be built | What does each unit cost? | my tender prices | library values of 26 Oct 2026 (figure not read) | cost against income decides the size | investment, return |
| 7 What may be built | Battery details | can't answer | 88 % of charged energy comes back; wear of the cells is charged by their use (no fixed EUR per MWh any more); no yearly loss of output | wear and losses reduce income | battery size |
| 7 What may be built | In which year's money are my costs? | my tender year | library costs in 2025 EUR, converted to 2030 at 2 % a year in the investment case; the sizing uses them unconverted | compares cost and income in one money | investment, return |
| 8 Prices and contracts | At what hourly price do I sell the rest? | can't forecast it; I pick a case | made-up shape, mean and negative hours shown; real 2024 Germany or Denmark West can be chosen | the uncontracted part earns this | merchant income, battery size |
| 8 Prices and contracts | What does my PPA say? | wind 65, solar 50 EUR/MWh; 70 % of each plant; 10 years; no pay at negative prices | the same (illustrative); paid on what is produced; settled in money against the hourly price | fixed income for the contracted share | income, risk; never the battery size |
| 8 Prices and contracts | What do I pay to draw from the grid? | from the operator's price sheet | 20 EUR/MWh on top of the hourly price; 0 for feeding in | charging from the grid costs this | battery income |
| 9 Reliability | How much of the possible energy must still reach the grid when units fail? | I know my PPA's availability clause, not this figure | 97 % of what the plant delivers without failures (the app's default, assumed); no "hours without supply"; price of energy not supplied 0 | failures of cable, transformer and units cost export | verdict of the delivery goal |
| 10 Outages | How often is the connection down? | operator's record | 0.2 % of the time, 12 h to repair (assumed, no source); feeding in and drawing sit on one cable and fail together | no export, no income | delivered share against the 97 % goal |
| 11 Technical limits | (the two connection limits are shown) | | 70 MW out, 20 MW in; a peak above 70 MW blocks the result | | as in step 3 |
| 12 CO2 | (nothing) | | all units 0 | | none |
| 13 Money | What return do I need? | equity 9 %; all capital 7 % | 7 % and 9 %, 2 % inflation | future income is worth less | value, battery size |
| 13 Money | How is building paid? | 40 % first year, 60 % second; 5 % reserve | the same | timing of spending | return |
| 13 Money | Do prices and costs rise? | 2 % a year | 2 % for every item | 25 years from one year | income and cost in later years |
| 13 Money | How fast do the plants lose output? | from the module and turbine warranties | solar 0.5 %, wind 0.3 %, battery 0 % a year | less energy later | lifetime income |
| 13 Money | Tax | my tax adviser | German corporate tax, municipal rate 400 %, write-off 20 / 16 / 10 years | tax on profit | return after tax |
| 13 Money | What PPA price do I need for my return? | 8 % wanted | finds the wind PPA price for 8 % over 25 years | a figure for negotiating | one line of the result |
| 13 Money | How much is borrowed, on what terms? | 70 % loan, 15 years, cover 1.2 (mine) | no loan; if I enter one, cover below 1.2 gives a warning (assumed floor, not my lender's) | lenders decide whether it is built | return on equity, cover ratio |
| 13 Money | Other income and cost | land rent per MW, insurance, certificates | lines offered without a figure: battery capacity payment, guarantees of origin (hint 0.3 to 2 EUR/MWh), land lease wind and solar, plant investment, insurance | they are not in the energy calculation | return |
| 14 Check | What did I leave as it was? | | count of assumed values | | honesty of the verdict |

**Inputs of the template with no place I can see in the steps** (each changes the result):
- panels-to-inverter ratio 1.2 (step 4 or 7);
- battery hours: the program sizes MW only, at 2 hours; hours can be set by hand from 1 to 4 (and the cap raised to 100 MW), but no question asks "how many hours" (step 7);
- battery wear "charged by use" has no value I can see or change; no yearly loss of battery output (step 7);
- the 97 % delivery goal: needs its question in step 9, in words of export, not of supply;
- a loan and the extra income and cost lines exist in the investment case's own editor, not in a Guided step;
- "no pay at negative prices" in the PPA (a tick in step 8);
- one price series drives four things at once: sale, purchase and both PPAs (step 8 must say so);
- the 8 ready cases (low prices, deeper midday dip, PPA −10 %, 30 % contracted, 15-year PPA, battery 30 % cheaper, 55 MW connection, faster ageing): they answer my real questions; the assistant's run can calculate them (two with a new sizing per run), but no Guided page lists them;
- money year and "prices taken as 2030 money without conversion" when I change the year;
- the internal grid size of 500 MW needs no place, but should not show.

**What I would bring and find no field for:** P90 yield of the assessor's report (the app shows P10, P50 and P90 of the hourly series, which is a different thing); turbine and inverter availability (failure data ship only for the connection); the operator's curtailment orders; cost of the connection itself (could go under "Plant investment"); permit shutdowns (night noise, bats); hectares for the battery. Whether each exists elsewhere: unknown.

## 3. The decisions that are really mine

- **Battery or not, and who decides the size:** let the program size it (cheapest for the price case I chose) or fix my own MW (my permit and plot) → a fixed size shows what it earns, a free size may be 0.
- **How much I contract:** 70 % or 30 % under PPA → more contract means steadier income for the lenders and less gain in high-price years.
- **Which price future I believe:** base, low, deep midday dip, or a real past year → the battery's value and the merchant income swing with it; the default is made up.
- **Connection size:** accept 70 MW for 101.7 MW of plant or ask for more → a smaller connection throws away more energy and makes the battery worth more; a larger one costs a fee I must enter.
- **Charging from the grid:** allow 20 MW or 0 → without it the battery only shifts my own energy (some support schemes require that).
- **What happens at negative prices:** switch off, or produce and pay → switched off, the PPA pays nothing for those hours.
- **PPA length:** 10 or 15 years → longer covers more of the loan, usually at a lower price.
- **Return I need:** 8 % → sets the PPA price I must reach.
- **How much export I may lose to failures:** 97 % delivered is the app's proposal; my PPA or lender may ask more → a stricter goal can ask for a second transformer or cable; a lost day costs that day's income, nothing else stops.
- **Space and permit:** hectares free for containers, height and noise limits → caps the battery; no field found.
- **Borrowing:** none, or a loan with my lender's cover ratio → the result then shows return on equity and the lowest cover.
- **Growth:** a second phase (more solar, a longer battery) → not possible, one year only.

## 4. What my site consists of

- Wind farm: 60 MW, as a number of turbines (count and size: unknown in the template) on a wide area, cables to a substation.
- Solar plant: 50 MWp of panels on a field, inverters (41.7 MW), own transformers.
- Battery: containers beside the substation, 0 to 50 MW, 2 hours; green outline and "New" when the calculation adds it.
- One substation with one transformer to 110 kV, one line to the operator's grid, **one meter with two limits**: 70 MW out, 20 MW in.
- Diagram: three units on one busbar, one connection, arrows mainly outwards. Map: turbines far apart, solar as an area, battery small. Plan: the substation.

**Would look wrong to me:** a load, a critical busbar, a diesel set or a UPS; "hours without supply" (my goal is the share of energy delivered); wind and solar drawn as "candidates" the program might not build (they are fixed); the grid as a 500 MW source; a battery drawn at 50 MW before the calculation; one turbine symbol for 60 MW with no count; medium voltage missing (the code has both busbars at 110 kV); "import" shown as large as "export".

## 5. The result page's first three lines, in my words

1. "A battery of X MW / 2X MWh pays: it adds Y EUR a year and brings back Z GWh that the 70 MW limit would have thrown away." (or: "No battery pays at these prices.")
2. "The project returns A % on equity over 25 years; value B EUR at 7 %."
3. "With failures, G % of the possible export is delivered, against the goal of 97 %. C % is lost at the 70 MW limit and D % in hours with negative prices."

Beside it: "prices are made up, not market data" and the count of assumed values, never hidden.

**For my board:** investment by unit; return with and without the battery; the PPA price needed for 8 %; the lowest cover ratio if I entered a loan; lost energy per year; the eight cases as one table (return and battery size per case); income by source (PPA, market, battery) per year; what is assumed. The three standard figures (investment, carbon-free share, grid checks) do not fit: carbon-free share is always 100 %.

## 6. Ten questions for the assistant

| # | Question | A good answer needs to know |
|---|---|---|
| 1 | Why 2 hours and not 4? | that the program sizes MW at 2 hours; that hours can be set from 1 to 4; that it may not guess the result |
| 2 | Why is my connection smaller than my plants, and is that normal? | 70 MW against 101.7 MW; that wind and sun rarely peak together; the lost energy of my run |
| 3 | The battery came out at 0 MW. Is something wrong? | the price case used, battery cost, the wear charged by use, that PPAs never change the size |
| 4 | Which price series should I use for a bank? | that the default is made up; the two real 2024 years and their limits; that banks use a price adviser's curve I can upload |
| 5 | What does "70 % pay as produced, financial" mean for my cash? | my contract fields; how settlement against the hourly price works; negative-price rule |
| 6 | My yield report says P50 and P90. Where do they go? | that the template has hourly series only; how to scale a series to my MWh; that the report's P90 has no field and the app's "P90" is of hourly values |
| 7 | What if the operator only gives me 55 MW? | the "tight connection" case; that it must be a new scenario; old and new figures side by side |
| 8 | Does the battery charge from the grid, and may it? | import limit 20 MW, the 20 EUR/MWh charge; that support rules are mine to check |
| 9 | Where do I enter my loan, and what is the 97 %? | the loan fields of the investment case (amount or share, rate, years, cover target) and the 1.2 warning; that 97 % is of the export without failures, assumed |
| 10 | Which numbers here are guesses? | the list of assumed values with source: place, zone, limits, prices, PPA, tax rate, outage of the connection |

Public figures quoted in the template's own notes (not checked by me): German day-ahead 2024 about 80 EUR/MWh and about 450 negative hours (SMARD, Bundesnetzagentur); PPA indices LevelTen and Pexapark, onshore wind about 60 to 80, solar 45 to 60 EUR/MWh in 2024-25.
