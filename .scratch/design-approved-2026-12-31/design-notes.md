# Redraw of the design pages, 31 December 2026

95 boards, one app, one mock data set. All figures are examples. Built with `go7.sh` from `v7/` into `canvas/project`.

## Pages

- **Remove from the artifact:** `G03Needs.dc.html`, `G04Growth.dc.html`. Years, loads and growth are now one step, so Guided has 12 steps.
- **Load:** NeedsDataCentre, G02Years, LoadRow, LoadWhy, LoadAll.
- **Network:** DcSite, SiteNetworkAuto, SiteNetworkChoices, SiteBusbar, ExpertNetwork.
- **Hour by hour:** DcHours, DcHoursBlocks, DcHoursFile, DcHoursLater, G05Profiles, ExpertSeries.
- **Data centre, all steps:** DcPlace, DcEquipment, DcPrices, DcReliability, DcOutages, DcLimits, DcCO2, DcMoney, DcCheck, DcResult.
- **Over the years:** UnitCostYears, UnitAgeing; same dialog in a library entry.
- **Expert:** ExpertLoad, ExpertGoals, ExpertScenarios, ExpertValues; ExpertStudies shows the check before a calculation; one study alone runs in Solver settings.
- **New in this round:** ExpertSolver (Solver settings), ExpertExplorer (Results > Explorer).
- **States without an own page:** sign-in, "Do I need a battery?", project menu (Home > More), versions, reports, files and people (project name > tabs), moving units (Site plan > Show > Move units), "What is on site today?", "Compared with today and with other ways".

## Owner's three points for Expert

| Point | State |
|---|---|
| Every value the engines read, in its own section | done for every field on the lists I was given; not compared field by field with the engine code. Solver settings and Network settings are new. Added: fast and spinning reserve times, planning reserve margin, process unit commitment, envelope floors, load-flow time base. "Find a setting or result" searches all of it |
| Names of the trade | done for sections, groups and fields in Expert; Guided keeps plain words |
| Results in depth | done: quantity, unit, year, scenario, period, contingency; up to five lines, table behind, own view, CSV. The curves are examples, not a calculation |

A transformer has one card with planning and network values. Ramps are in MW/min.

## Pattern of a result's detail page

A row under the result opens the chart, the table behind it, how it is calculated, the source and Export. Guided is short, Expert adds method and source. "What to build and what it costs", "Cost over the lifetime" and similar rows are built on it; **all other detail pages follow this pattern**.

## From the review of all templates (combined.md)

- **Drawn:** G-1 (products), G-2, G-3, G-4, G-5, G-7, G-15, G-16, G-17, G-22, G-23; E-1 (products and ramps), E-2, E-5, E-7, E-8, E-10.
- **Only in part:** loads stay in MW, not kW or kVA; "replaced" or "taken away" does not change the example result yet; E-10 has no cost split by part.
- **Not yet:** G-6, G-8 to G-14, G-18 to G-21; E-3, E-4, E-6, E-9, E-11.
- **Next step:** "Show as", the same pages with the content of the other templates.

## Green outline

Data centre: new since the year before. Port: all equipment that is new since today, because its pictures were made that way. The caption under each picture says which.

## Checklist

"Clicked" means a browser test does it. "Drawn" means built and looked at by me, not clicked through as a whole job.

| Line | Page | State | Reason |
|---|---|---|---|
| O1 years, loads, growth in one step | NeedsDataCentre, G02Years, ExpertLoad | done | typing and column dragging clicked |
| O2 picture per carrier | same, LoadAll | done | one unit per chart, carriers never added |
| O3 100 MW split | same | done | 78, 16, 6 MW; 48,134 calculated checks |
| O4 busbars in Guided | DcSite, SiteNetworkAuto, SiteNetworkChoices, SiteBusbar | done | new busbar, proposal, three choices, undo clicked |
| O5 what must stay on | LoadRow, NeedsDataCentre | done | per load in MW, with the total beside it |
| O6 Why? | all Guided steps, LoadWhy | done | also what happens if left; racks only as a helper |
| O7 stays, then jumps | NeedsDataCentre | done | clicked, in words too |
| O8 load over time | DcHours and variants, G05Profiles, ExpertSeries | partly | the port has the same editor; only the data centre was clicked through completely |
| O9 two personas | all | partly | my own check finds no input in two Expert sections; the readers must judge the use |
| O10 earlier remarks | four views, Assistant | partly | pictures by year now exist for port and data centre; the 3D view cannot be turned |
| O11 pictures | see next table | done | |
| G first report, 1 to 20 and flow | Dc and G pages, results | done | |
| G 21 invented "usual range" | inputs | partly | removed from inputs; library values still show low and high from the example data |
| G second report, 13 | ResultMissed, SiteBuild, SiteRead, Failed, MonthlyValues, PhoneResult, Settings | done | |
| E report, 15 and 8 smaller | Expert pages | done | one section owns each value; failures are edited only in Outages |
| E structure | ExpertGoals, ExpertScenarios, ExpertStudies, ExpertValues | done | |

| Picture | Page | State |
|---|---|---|
| Load growth, load over time, split | Years and load, Hour by hour | done, moves at once |
| Prices | DcPrices, G07Prices, LibraryPrice | done; year, week, day |
| Technology cost, ageing | "Over the years" on a unit and in the library | done; battery, solar, electrolyser |
| Solar and wind by month | same dialog, third tab | done |
| Outages over the year | Outages, by button | done |
| Network, site area | Diagram, Site plan | done |
| Results after a change | OutOfDate, ExpertResults | done; old charts stay, marked out of date |

| Job | State |
|---|---|
| Guided 1 to 5 | done. 1 clicked to the result; 2 to 5: the deciding clicks |
| Expert 1, site from nothing | partly: adding busbars and voltages clicked, the full A and B site not |
| Expert 2, 3, 5 | done, clicked |
| Expert 4, priorities in two scenarios | partly: priorities clicked; comparing the two scenarios is drawn, not clicked |

## Places and values typed twice

| | Before | After |
|---|---|---|
| Subjects entered in more than one place, Expert, data centre | 16 (119 rows of 627) | 0 between the input sections |
| Expert clicks that lead into a Guided step | not counted | 0 of 5,275 |

Before is the Expert reader's list. After is my own automatic check by input name; two inputs with different names for the same thing would escape it. The number of places per job was not counted on the old pages, so there is no before and after per job.

## Different from the brief

- In a wide diagram with an open card, the diagram text falls below 13 px.
- A unit's card shows its failures and links to Outages; it does not edit them there.
- The 3D view cannot be turned; units cannot be dragged in it.
- Changed results are simple formulas, not a calculation.

## Mock data

Library curves and bands are examples. Their publishers are called "Example source A" and so on, never a real name, and they carry the mark "Example data". Cost and hours without supply come from one simple formula that follows load, goal, permitted equipment, money limit and prices.

## Still open, by function id

- **Site and map:** A46 place a busbar on the map; A50 public power line as a route; A56, A63 turn the 3D view, 3D at one hour; A58, A59, A60, A62 buildings; N05 draw a cable route.
- **Adding:** A13 a value the card does not list; C02 classic test networks.
- **Results and reports:** G04 filter charts by carrier; G31 default chart per kind of unit; G53, G54 compare and comment on reports; N10 money result with and without end value side by side; D10 log of one calculation.
- **Assistant:** A81 sweep with a review of its cases; H45 try again, edit, go back; H46, C50 a goal followed over rounds; H52 pause and continue; H54 mark for checked answers; H63, H66 proposals to remember.
- **Other:** B46 whether typical days judge the year fairly; who changed what; phone pages other than the result; other languages.

## Third round, 31 December

All must-fix points of the three readers are built (Expert 6, Guided 3, first click 7). Also built, asked for by the owner:

- **How several years are planned:** three ways to choose, in Settings and in Solver settings. "All years together" is only marked as chosen in the example; the default waits for the measurement.
- **Calculation settings** at the end, before "Calculate".
- **Can everything run?** One check for all engines. Missing values stop a calculation, unusual values are warnings. One button confirms all unusual values. Pages: GuidedPreCheck, ExpertStudies.
- **Scenarios** (Scenarios, ScenariosRunning, PriceScenarios, ExpertScenarios, ExpertScenariosRunning): tree with states, one table to fill, one check, "Calculate all" with a queue, comparison with the base case. The old list of scenarios is gone; everything is in one place.

How the scenario table behaves:

- A row appears when a value differs in any scenario, or by "+ Value".
- A value follows the scenario above it until it gets its own. A change goes on to the branches that had the same value.
- Expert: "+20 %" is taken from the base case, and any value of the project can be added as a row.
- A scenario with a missing value stays out of the queue; the others run.
- Two at once is the start value; Expert can choose 1, 2 or 4. How many really fit depends on the computer and must be measured.

Must change when the real tool is built:

- The usual battery price (220 to 360 euros per kWh) comes from the example library.
- Run times and progress are examples.

Fourth round: phase shift, model T or pi, voltage set point, capacitance, excitation and exciter model, Q(U), a unit's own discount rate, stand-by and shut-down cost are drawn now. Water inflow was drawn before (Time series). The example result now follows the CO2 goal and the agreed grid power.

Simplified: the map and 3D pictures keep the old engines when the plan changes; one efficiency for charging and discharging; shadow prices are example rows; an outage names a kind of transformer, not one of several; loads from ship and truck arrivals are not built; country prices for mine and island are not built; "Show as" is step 2.

## Tests on the last build

- 95 pages, 239 views, 7,515 clicks in four parts: no problem. 57 must-fix, 27 scenario, 198 result view, 88 formula (CO2 goal and grid power, all templates), 250 entry, 25 dragging and 9 grid checks, two reader rounds (rd4, rd5); 1,588 rule, 48,134 load, 271 curve tests: none failed.
- Browser tests on `canvas/project`: all passed, no page error. Value checked by dragging: total of a year, line between two loads, block of a day, site corner, unit on the site plan, own price projection. Not dragged with a value check: step year, power-cut order, special times.
- Repeat with `t.sh` (every click), `v7/must.js`, `v7/scen.js`, `v7/d7.js`, `v7/tviews.js`, `v7/tnew.js`, `v7/tgrid.js`, `v7/tadd.js`, `v7/jobs.js`, `v7/mouse.js`, `v7/trule.js`, `v7/tload.js`, `v7/tprof.js`, `v7/tone.js`.
- The 21 data centre pictures have no entry in `blob-map.json`; they load from `img/` in the project folder and must be published with it.
