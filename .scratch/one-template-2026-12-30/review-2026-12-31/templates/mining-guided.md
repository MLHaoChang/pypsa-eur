# Mining concentrator, Guided reader (part 1)

Checked against current master (`wt-master`, 01dbd662b0, 31 December): `project_templates/eh_concentrator.py` (unchanged since the 24 December copy), `eh_concentrator_staged/eh_template.json` (new `site` block: products and goals), `eh_templates.py`, `eh_site.py`, `services/run_profiles.py`, `services/adequacy/product_system.py`, `product_reliability.py`, `assumed_ranges.py`, `services/integrated_design/engine.py`, spec.md. Figures marked "template" are the file's demo values; "my arithmetic" is worked from them; "mine" is what a real manager brings. Nothing else is given a number.

## 1. Who I am

General manager of the concentrator of a copper mine, at the end of a long, weak line.
- **By heart:** tonnes per hour through each mill line, ore hardness by pit zone, kWh per tonne (I see it on the daily report), head grade, recovery, concentrate grade and moisture, live tonnes on the coarse pile, shed stock, vessel dates and parcel sizes, demurrage, reline and shutdown calendar, what a lost mill hour costs, how long a mill takes to come back, which tanks sand up when the power goes, water and tailings pumping, the three-shift roster, my connection contract's MW and my monthly power bill.
- **Not known:** fault level, MVA, "non-firm envelope", SCR, N-1, ride-through curve, why a mill start moves the voltage for the whole district, what a battery can and cannot do for a mill, discount rate versus WACC, wholesale versus network price, why the calculation looks at 1,030 hours and not at a year.

## 2. The path for my site (steps of STEP-ORDER-1; page names in brackets)

| Step | The question in my words | My answer (template value) | Can't answer: default | Why do you need this? | Effect on the result |
|---|---|---|---|---|---|
| 1 Place (G01) | Where is the plant? | mine: my coordinates | Template has no place (x = 0, y = 0); solar and prices are a synthetic year, tariff marked DE | "The sun at your place sets how much solar is worth; the country sets prices and grid rules." | Solar yield, price level, grid code |
| 2 Years (G02) | When do you expand, and how far ahead do you plan? | 2027, 2030, 2035; plan to 2045 | Weights 3 / 5 / 10 years follow from the years | "Each expansion year is sized on its own; the years between are costed." | Everything by stage |
| 3 Site today (G02b) | What stands there now? | Mine feed, 1 crusher, 2 mill lines of 550 t/h (8.8 MW each), flotation for 1,100 t/h (2.2 MW), coarse pile 19,200 t live (24 h), shed 40,000 t, 3 MW services, one 110 kV feed to a 33 kV site, 25 MW | Fault level 150 MVA (no public value found, operator's governs); grid out 0.2 % of the time, 12 h to repair (assumed, no source) | "What you already own costs nothing new; only what is added is priced." | Sunk plant; what a stop can be caught up with |
| 3 | Is your connection guaranteed? | 2027 no: 25 MW, cut to 15 MW in 300 h a year (two winter spells of 150 h); firm 25 MW from 2030; 35 MW from 2035 | Dates of the two spells (15 January, 17 November) | "In hours when the grid gives you less, something must slow down or another source must fill in." | Milling lost in 2027, pile and battery size |
| 4 Needs and products | How much ore, and what comes out? | 800 t/h; head 0.6 % Cu, recovery 88 %, concentrate 28 % Cu, so 1.89 % of the ore becomes concentrate (15.1 t/h, my arithmetic) | none: all mine | "Tonnes times kWh per tonne is your power need; the concentrate is what the vessels wait for." | Load 18.0 MW in 2027 (my arithmetic), vessel size |
| 4 | What does a tonne cost in power? | Crushing 0.8, grinding 16 (SAG 8 + ball about 8.3 by Bond 1952: Wi 14 kWh/t, 2 mm to 150 µm), flotation 2 kWh/t | Bond inputs if I only know the total | "Harder ore needs more power for the same tonnes." | Peak load, energy bill |
| 4 | What else draws power around the clock? | 3 MW (pumps, water, offices) | 3 MW | "This part can never be slowed." | Base load |
| 5 Growth | How does the feed grow? | 800, 1,000, 1,200 t/h; third mill line and second flotation line (550 t/h) in 2035 | "Stays the same, then jumps" | "The last year before an expansion is the tightest." | Load 21.8 MW in 2030 on 25 MW, 25.6 MW in 2035 on 35 MW (my arithmetic) |
| 6 Hour by hour (G05) | Does the plant run evenly? When do vessels come? | Flat, 24 h, all days; one vessel every 21 days, loaded in 24 h: 7,774 / 9,717 / 11,660 t (my arithmetic from the template) | Sun and price shape: synthetic | "A stop just before a vessel hurts more than one just after." | Shed level, lost tonnes at a vessel |
| 7 What may be built (G06) | What may be added, and how much room is there? | Solar up to 40 MW, battery up to 20 MW for 4 h, pile extension up to 60,000 t at 25 EUR/t, in each stage | Solar and battery prices (pack 2026-12-25), battery losses 5 % each way, solar fading 0.5 % a year, pile life 25 years | "The calculation picks the cheapest mix inside these limits." | Sizes, investment |
| 8 Prices (G07) | What do you pay for power? | mine: my bill | Network 3.5 ct/kWh by day (8 to 20 h), 2.0 at night; energy 55 to 125 EUR/MWh with evening and winter peaks; all synthetic | "Expensive hours are when solar, battery or a slower crusher pay." | Running cost, solar and battery size |
| 9 Reliability (G08) | How much of the year's contracted concentrate must reach the vessels? | mine: my sales contract | 99 % of the contracted yearly amount (app's default, assumed); electricity: 3 h a year without supply (assumed) | "This is the goal the design is judged against when units fail." | Verdict: goal reached or missed, per stage |
| 9 | If a parcel is short, may the rest follow, and by when? How much can the load-out move in an hour? | mine: contract terms, load-out rate | Late within 720 h (30 days) counts as delivered "with make-up"; load-out limit: nobody has said, and until it is said only "delivered in time" can prove the goal | "Late is not lost: what follows within the period still counts." | Two shares: in time, and with late delivery |
| 9 | What does a tonne of concentrate that is lost for good cost you? | 1,300 EUR/t of concentrate (about 25 EUR/t of ore): margin after variable cost | none: only I know it | "The sizing weighs every stop against this; too low and nothing is built to prevent it." | Whether pile, battery or solar are built (the sizing itself knows no late delivery) |
| 9 | What may stop, and for how long? | Crusher: any time while the pile lasts. Mills: no; not below 60 %, 12 h on once started, 4 h off once stopped, 4 h back to full rate. Flotation: follows the mills, not below 50 % | Ride-through 15 %:1 s, 30 %:0.2 s, 50 %:0.05 s (demo, "unit's tested curve governs") | "A short dip can trip a mill; getting it back costs hours of tonnes." | Tonnes lost per grid event, restart check |
| 10 Outages and maintenance (G09) | How often does each unit break down, and for how long? | mine: my downtime records per unit | Published ranges, good to bad case, failures a year × hours each: crusher 9.7 × 7.9 to 11 × 205; mill 14 × 2.4 to 28.5 × 22.6; flotation line 5.4 × 6.3 to 19.5 × 14.9; pile with feeders and belts 12 × 1.1 to 127.5 × 3.7 (sources named in `assumed_ranges.py`). Whether the template gives them to its units by default: unknown, the template file sets none. Grid 0.2 %, 12 h (assumed) | "A unit without failure data never fails in the calculation, and then no figure is shown." | Share of concentrate delivered, as a range |
| 10 | When do you stop on purpose (relines, shutdowns)? | mine: my shutdown calendar | None in the template. The engine has maintenance windows, but says "planned maintenance that the project states is not counted yet" and that the modelled hours have no season | "Stops you plan can be placed after a vessel." | None today: must be said beside the answer |
| 11 Technical limits (G10) | How are the mills started? | Variable-speed drive, largest motor 6,000 kW | Voltage limit of the grid code; inverter size 60 MVA | "Starting a big motor pulls the voltage down for everyone on your line; the operator sets how far." | Pass or warning on mill start |
| 12 CO2 (G11) | Do you have a target? | mine: owner's target | Grid 0.35 t/MWh; no price, no limit | "A limit forces more solar than cost alone would." | Solar size, carbon-free share |
| 13 Money (G12) | What return, and is there a ceiling? | mine: owner's hurdle rate | 7 %, inflation 2 %, German tax (trade tax rate 400 %), no loans, no ceiling | "The same plant looks cheap or dear depending on this rate." | Net present value, what is built |
| 14 Check (G13) | Are these my figures? | Count of values still the template's | | | Assumed count on the result |

**Inputs that change the result and have no step asking for them** (each needs a place or a closed row):
1. Shed size (40,000 t) and loading time (24 h): no "storage of the product" question.
2. Crusher headroom (1.4 × feed): decides whether crushing can move to cheap hours.
3. Flotation line size and its lower limit; "no slurry tank between mills and flotation".
4. Head grade, recovery and concentrate grade as three values (only the 1.89 % follows from them).
5. The calculation window: 1,030 h from early September per stage, weighted to the year. The template's own note says the 300 curtailed hours of 2027 lie outside it, so the default result does not contain the curtailment I was asked about in step 3. Still so on master: the full year is an option of the builder in code only, not in the run profile and not on any screen ("the year build holds them"). This must stand beside the answer, with a way to run the year.
6. The operating check: mill lower limit and on/off times are checked in two sample weeks only, not in the plan.
7. Grid CO2 factor, battery duration (4 h) and losses, solar fading, pile lifetime, period weights, solver choice, number of solves (6).
8. Site fault level as 0.9 of the connection's; site voltage 33 kV, grid 110 kV.
9. Restart time (4 h) and ride-through curve: used by the dip screens only; the plan uses the 4 h minimum stop. Two numbers for one thing in my eyes.
10. Bond's Wi, F80, P80: shown in the ledger, but the 16 kWh/t is typed in, not worked out from them. An input that changes nothing.

**Missing for a real plant:** planned shutdowns and relines (an input exists, it is not counted); the load-out limit per hour (asked for by the reliability study, set nowhere in the template); demurrage and dead freight for a late parcel; standby diesel sets; tailings, thickeners, filters, regrind, water supply as own units; ore hardness that varies; the road or rail leg to the port; concentrate moisture; metal price.

## 3. The decisions that are mine

| Decision | Choices | Consequence in one sentence |
|---|---|---|
| What may stop | Crusher only / crusher and one mill line / nothing | The more may stop, the less solar and battery is needed, but every mill stop costs its restart hours. |
| How long a mill may be off | 4 h least (template) / my own figure | A longer least stop makes short grid cuts more expensive than they look. |
| A vessel short of cargo | May follow within 30 days (default) / my contract's period / never late | The reliability goal counts late tonnes as delivered within that period; the sizing still prices every short tonne at 1,300 EUR as lost for good, and demurrage has no input. |
| Share that must arrive | 99 % of the year's contract (default) / my contract's figure | A stricter share needs more reserve in mills, pile or power. |
| Growth | 800, 1,000, 1,200 t/h in 2027, 2030, 2035 / even ramp / own years | 2030 is the tight stage: 1,000 t/h on 1,100 t/h of mills leaves 10 % to catch up a stop. |
| Non-firm years | Accept 15 MW in 300 h until 2030 / pay for firm earlier / bridge with battery or pile | At 15 MW I can mill about 640 t/h of the 800 (my arithmetic), so each 150 h spell holds back about 24,000 t of ore unless something bridges it. |
| Bigger pile or battery | Pile at 25 EUR/t / battery / both | The pile lets the crusher wait, not the mills; only power keeps the mills turning. |
| What is on site today | Template flowsheet / my own units and ages | Units I own are free in the result; wrong sizes here make every later figure wrong. |
| Space and permits | Solar up to 40 MW, battery 20 MW, pile 60,000 t / my limits | Land for 40 MW of solar is large; if my lease is smaller, the cheapest plan is not buildable. |
| Goal | Cheapest over the life / no lost vessel / CO2 target | "No lost vessel" buys reserve that cost alone would not. |

## 4. What my site consists of

- **Flow, left to right:** pit (run-of-mine ore) → primary crusher → coarse-ore stockpile (19,200 t live, extension possible) → mill line 1, mill line 2 (line 3 from 2035), each SAG plus ball mill, 550 t/h → flotation (line 2 from 2035) → concentrate shed (40,000 t) → load-out → vessel every 21 days. Tailings leave flotation to the dam; water comes back. Flows in t/h, stocks in t.
- **Power side:** grid at 110 kV → one feed → site busbar at 33 kV → feeders to crusher, each mill line, flotation, services (3 MW); solar and battery, when built, on the 33 kV bar. The template has no transformer and no line as units, both buses sit at the same point; I expect to see my main transformer and the incoming line, with its length.
- **Diagram:** two layers that must not be mixed: thin lines for power, thick arrows for ore, slurry and concentrate. Stockpile and shed drawn as stocks with a level, not as batteries.
- **Plan and map:** pit and crusher apart from the plant, conveyor to the pile, mills and flotation in one building, tailings dam as the largest area, the shed at the plant or at the port (the template does not say; "vessel" implies a port many km away).
- **Would look wrong:** halls, racks, cooling, quay cranes or "IT load"; the mine drawn as a generator; the stockpile hanging on the electrical busbar; "MW" for the mine, "MWh" for the pile; mills called "process_critical links"; a load curve with two shifts and quiet weekends; the lost concentrate shown as a unit on the site; no tailings and no water anywhere; a ship beside an inland plant.

## 5. The result's first three lines, in my words

1. "Every vessel sails full in 2027, 2030 and 2035" or "Vessels sail [n] t short a year, worst in [year], because [the grid was cut / a mill tripped]".
2. "Build: [n] MW solar, [n] MW battery, [n] t more pile, by year. Investment [n] M EUR; power cost per tonne of ore falls from [n] to [n] EUR."
3. "Weak points: with breakdowns, [n] to [n] % of the year's concentrate arrives in time, [n] to [n] % within 30 days, against a goal of 99 %; mill start pulls the voltage down by [n] % against a limit of [n] %; one line trip costs [n] h and [n] t; the 2027 grid cuts are not in this calculation." Plus "[n] values are still the template's".

**For my board:** tonnes of concentrate shipped in time, late and lost per year and stage, against the 99 % goal; EUR lost against EUR invested; power cost per tonne of ore and per tonne of concentrate, before and after; what the non-firm years cost and what firm power from 2027 would be worth; payback and net present value against "the site as it is"; the shed level over one shipping cycle as one chart; the list of assumed values. The template's rules warn that net present value per stage is not available; the board will ask for it.

## 6. Ten questions for the assistant

| # | My question | What a good answer needs to know |
|---|---|---|
| 1 | Why does starting a mill bother the grid operator? | Fault level 150 MVA, motor 6,000 kW, start method, the code's voltage limit; said in plain words, with my figures. |
| 2 | I have wound-rotor motors with liquid starters, not variable-speed drives. What changes? | The start methods the engine knows, the effect on the start check, that drive cost and losses are not in the model. |
| 3 | What does "non-firm" mean for my mills in the 300 hours? | 15 MW cap, 3 MW services, 18.8 kWh/t; and that the default window does not contain those hours and the year run is not offered. |
| 4 | A late vessel is not lost concentrate. How do I enter demurrage instead? | The 30-day make-up period and the two shares (in time, with late delivery); that the sizing prices short tonnes at 1,300 EUR/t as lost; that demurrage has no input. |
| 5 | Why 7,774 t per vessel? Mine take 10,000 t. | Vessel = year's concentrate over 17 vessels; how to set my own parcel and interval. |
| 6 | Where do I put the reline in March, 4 days, one line? | That a maintenance window can be stated but is not counted yet, and that the modelled hours have no season. |
| 7 | Can a 20 MW battery keep a mill running through a grid trip? | Battery size and hours, mill 8.8 MW, the ride-through curve, and that the hourly plan cannot see seconds. |
| 8 | Why solar if my connection is big enough in every stage? | Peak load against connection per stage, price shape, tariff; that it is built for cost, not for supply. |
| 9 | Softer ore in 2030, 14 instead of 16 kWh/t. What happens? | Where specific energy sits, that it is one value for all years today, and that changing it marks the result out of date. |
| 10 | Which of these figures are yours and which are from a source? | The ledger: demo or sourced per value, and the count of assumed values. |

In every answer: my words (tonnes, lines, vessels, relines), my site's numbers, the page I am on, a change only as old and new value with Apply or No, and "unknown" where the model has nothing.
