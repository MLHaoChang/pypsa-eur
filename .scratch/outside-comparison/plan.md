# Outside comparison (OUTSIDE-CHECK-1): plan

**Goal.** Three complete sites, each calculated by the app and by sources that are independent of it, from sizing to net present value. Part A does that now with open tools and published cases. Part B writes the files someone with commercial tools can check later.

## Choices for you (recommended first)

1. **Third site.** (a) Hybrid independent-producer plant (`eh_ipp_hybrid`): finance is the richest chain and SAM's engine can check it. (b) Hydrogen hub (`eh_h2_hub`): shows electrolyser sizing, but we found no published result for it.
2. **Island data.** (a) Public Ouessant year (real load and weather, 8,760 h, one published design). (b) The template's made-up week: faster, proves less.
3. **Outside sizing tool.** (a) oemof.solph + CBC: other model builder, other solver. (b) Our own equations + GLPK, as in the try-out: no third-party modelling, but we wrote both sides. (c) REopt.jl: a more different method; needs Julia, and inline PV data (not tried).
4. **Outside tools in the tests.** (a) Run once, store inputs, figures and script; tests run only the app. (b) Install them in CI: catches a changed outside tool, adds dependencies (one GPL).

## Sites, tools, published anchors

| Site | Source of data | Published anchor |
|---|---|---|
| Island microgrid | Ouessant (choice 2) | its published design, as an upper bound: an optimiser with the same inputs and cost rules must not cost more than the rule-based run |
| Data centre | `eh_datacenter`, made into a campus with an electrical layout | IEC 60909-4 network; TM 5-698-1 availability (only if the app's block diagrams can express it: not checked) |
| Third (choice 1) | `eh_ipp_hybrid` and its stored price series | SAM, run here with PySAM |

The templates are small (3 buses, at most 7 generators). No client data, nothing from the confidential data-centre issues.

| Step | App uses | Outside | Independence |
|---|---|---|---|
| Sizing, dispatch | PyPSA, linopy, HiGHS | choice 3 | good: nothing shared. Same method (linear programme), so it cannot show that the method is wrong |
| Load flow | pandapower (campus), PyPSA | OpenDSS | good |
| Short circuit | pandapower, IEC 60909 | our calculation from the formulae; 60909-4 figures | **weak**: the standard is sold, the formulae are read from free descriptions, and the published network tests pandapower, not the app's campus builder |
| Reliability | own engine | exact enumeration per site; TM 5-698-1 | fair; we write the enumeration |
| Net present value | own engine | PySAM (third site); spreadsheet-like sum (others) | good / fair |

## Compared figures and allowed differences

Committed with the outside figures **before** the app is run on a site, and never widened.

| Step | Figures | Allowed |
|---|---|---|
| Sizing, dispatch | cost per year; size of each asset; energy by technology; unserved energy | 0.01 %; 0.5 % or 10 kW; 0.5 %; 0.1 MWh |
| Load flow (peak, lowest-load, highest-export hour) | bus voltage; branch flow; losses | 0.0001 pu; 0.1 % or 1 kW; 0.5 % |
| Short circuit | Ik''; peak current | 1 %; 2 %; published network 0.1 % |
| Reliability | unavailability; unserved energy | 1 % (exact); 3 standard errors (sampled) |
| Net present value | NPV; yearly cash flows | 0.01 % on the same inputs; SAM as the existing fixtures |

If several size sets cost the same, sizes are not comparable: the outside side then solves with the app's sizes fixed and must get the same cost.

**Differences in method, listed before each run** with size and direction: replacement and salvage (annuity in the app, explicit replacements in Microgrids.py; computed per site); diesel fuel at no load (needs on/off decisions: a linear model burns less); transformer model (pandapower and OpenDSS differ slightly in magnetising branch); tax (US rules in SAM only); battery wear; one week weighted to a year. The app refuses an unlimited build size, so both sides get the same ceiling.

## The chain

The outside side runs as one chain: its sizes → its dispatch → its load flow, short circuit, reliability and NPV. Where the end figures differ, each step is also run on the app's input to that step, which shows where the difference starts. Only step by step: the 60909-4 and TM 5-698-1 anchors (other networks). Not compared: grid-code verdicts and control strategy.

## A difference

Each is either explained by a listed method difference, with its number recomputed, or becomes an issue with the number. An unlisted explanation is written down as found afterwards. Fixes are separate work.

## Result

Tests in `pypsa-gui/backend/tests/outside_comparison/` (app side against stored figures), and one page a customer or bank can read: per site what was compared, with what, both figures, and what was **not** checked.

## Part B: export for a later check with commercial tools (none needed now)

One folder per site: all inputs, the app's results, an empty "other tool" column, the method differences.

| Outside tool | App has today | Missing | Testable here |
|---|---|---|---|
| PSS/E | RAW, SEQ, DYR and scripts for campus studies | the folder and result sheet; RAW for a site that is not a campus | no |
| PowerFactory | DGS export; reads bus results back and compares within 1 % | the folder and result sheet | no |
| HOMER | nothing for it | hourly load and resource files, component and cost table, result sheet. HOMER's import format not checked | no |
| SAM | nothing (a test script builds PySAM inputs) | per-site generation profile and financial inputs | with PySAM yes; the SAM program no |

Network as netCDF, CSV, Excel and MATPOWER exists already.

## Packages (each at most about 1,500 changed lines; in this order)

| # | Content | Lines, estimate |
|---|---|---|
| 1 | Common harness and tolerances; island: sizing, dispatch, load flow, NPV | 1,200 |
| 2 | Data centre: sizing, load flow, short circuit, reliability | 1,500 |
| 3 | Third site: sizing, dispatch, SAM finance | 1,200 |
| 4 | Export folders (part B) | 1,000 |
| 5 | Published anchors and the one page | 600 |

A second session reviews each package and recalculates one figure itself; you read the page. Test time: the try-out takes 5 s; a full-year solve of the same small island in the app took 39 s. Estimate for all three sites: 2–4 minutes.

## Try-out (done, `tryout/`)

A made-up island feeder, 6 hours, PV, diesel, battery; app (`run_simulation`, its NPV and power flow) against our equations in GLPK and OpenDSS. Outside figures were committed before the app ran.

Cost per year 269,006.22 EUR on both sides; sizes 1.600 / 0.166 / 0.680 MW on both (below 1 W apart); NPV of cost −2,641,143 EUR on both; load voltage 0.985723 pu (3e-10 apart); feeder losses 3.920 kW on both; diesel busbar output 170.40295 against 170.40300 kW (solver stopping point). All within the fixed differences.

It shows the way works, not that the app is right on real sites. The NPV step used only the app's discounting function, not its finance engine. Short circuit and reliability were not tried. Two changes after the outside figures were committed, allowed differences unchanged: the app refuses an unlimited build size, so both sides got a 10 MW ceiling none reaches; my script had left the slack set-point blank (my error).

**Not checked:** REopt.jl and Julia; HOMER and SAM file formats; whether PySAM covers the hybrid site's contract form; the TM 5-698-1 drawing.
