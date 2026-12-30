# Outside comparison (OUTSIDE-CHECK-1): plan

**Goal.** Three sites, each checked against sources independent of the app, on what users run. The table below says what is compared on which site; the customer page prints it. Part A uses open tools and published cases now. Part B writes files for a later check with commercial tools.

## Choices for you (recommended first)

1. **Data centre: the shipped island rules** (`island_constraints`: reserve, stored energy, frequency; they size units). (a) Write them on both sides, from the stated rules: compares what users get; larger package. (b) Switch them off on both sides: cheaper; the page says the shipped setting was not compared.
2. **Third site.** (a) Hybrid independent-producer plant (`eh_ipp_hybrid`): the value is the chain from dispatch to money. Wind and solar are fixed at 60 and 41.7 MW, so only the battery is sized. (b) Hydrogen hub: tests electrolyser sizing; no published result found.
3. **Island data.** (a) Public Ouessant year: real load and weather, round-number costs, from a demonstration notebook, not a published design study. (b) The template's made-up week: faster, proves less.
4. **Outside sizing tool.** (a) oemof.solph + CBC: other model builder and solver. (b) Our equations + GLPK, as in the try-out: we wrote both sides. (c) REopt.jl: a more different method; needs Julia and inline PV data (not tried).
5. **Outside tools in the tests.** (a) Run once, store inputs, figures and script; tests run only the app. (b) Install them in CI: catches a changed tool; adds dependencies (one GPL).

## What is compared where

| Step | Island microgrid | Data centre | Hybrid plant |
|---|---|---|---|
| Sizing, dispatch | compared | compared: the integrated design's sets | compared (battery only) |
| Load flow | compared | compared | not compared |
| Short circuit | not compared | compared (weak) | not compared |
| Hours short | not compared | compared | doesn't apply: no load |
| Net present value | compared (yearly discounting only) | not compared | compared (SAM) |

Grid-code verdicts, the integrated design's grid checks and the control strategy are not compared. No client data, nothing from the confidential data-centre issues.

## Data centre: what users run

The integrated design (#3351, on master) searches sets of whole units for the cheapest that reaches the reliability goal. Outside, we count **all 70 sets** on offer (0–4 generators, 0–6 batteries, one or two transformers): cost of each with the outside solver, hours short by exact enumeration, then the cheapest set reaching 3 h a year. The search is compared with that list. The app's hours short are sampled, with a range (the chosen set: 0.05, range 0 to 5.98): the exact figure must lie inside it, and a longer check run must bring the sampling error to 2 % of the value (whether it can is not tried). Issue 47 is changing the dispatch rows, so this package pins a commit.

## Sources per step

| Step | App | Outside | How independent |
|---|---|---|---|
| Sizing, dispatch | PyPSA, linopy, HiGHS | choice 4 | the solver chain is separate; **the inputs and our reading of them are shared**; both are linear programmes, so a wrong method would pass |
| Load flow | pandapower, PyPSA | OpenDSS | solver separate |
| Short circuit | pandapower, IEC 60909 | OpenDSS with the standard's equivalent voltage source and corrected impedances (not tried) | network solution separate; correction factors from free descriptions of the sold standard: **weak** |
| Hours short | sampling engine | exact enumeration | fair: we write it |
| Money | own engine | PySAM (hybrid); plain sum (island) | good / fair |

The campus layout is drafted by the app. The outside side starts from a written data sheet (ratings, lengths, uk, impedances). Where a sheet value could only be copied from the draft, only the solver is independent, and the page says so.

## Fixed before the app is run

The shipped templates' results are already public in this repository. So each template gets slightly changed inputs (stated, for example load +7 %), the outside figures are committed, then the app is run. Allowed differences are never widened.

| Step | Figures | Allowed |
|---|---|---|
| Sizing, dispatch | yearly cost; size of each asset; energy by group of equal units; unserved energy | 0.01 %; larger of 0.5 % and 10 kW; 0.5 %; larger of 0.001 % of demand and 0.1 MWh |
| Load flow (peak, lowest-load, highest-export hour; same dispatch on both sides) | voltage; flow; losses | 0.0001 pu; larger of 0.1 % and 1 kW; 0.5 % |
| Short circuit | Ik''; peak current | 0.1 %; 0.1 %, unless a listed method difference says more |
| Hours short, unserved energy | exact against exact; sampled against exact | 1e-6 relative; within 3 standard errors, the error at most 2 % of the value |
| Net present value | NPV; yearly cash flows | 0.01 % of the investment; SAM: 1e-9 relative, as the existing fixture test |

- Each size is reported as between its limits, at zero or at the ceiling. Only "between" counts as tested.
- Equal units are compared as a group: the solver may put all output on one of them.
- Several size sets at the same cost: the outside side solves with the app's sizes and must get the same cost.
- **Island fuel, a second check:** fix the notebook's sizes, battery losses and first and last charge, and minimise fuel. The app and the outside solver must agree, and neither may burn more than the notebook's rule-based run: 401,492 litres a year (1.673 GWh). The notebook's 5.659 M$ is that figure discounted over 25 years at 5 %. How far below is expected is set by the outside optimum, committed first.

Method differences are written down per run before it, with direction and size (list in `appendix.md`).

## The chain and a difference

The outside side runs its own chain (sizes, dispatch, grid, reliability, money). Where an end figure differs, each step is also run on the app's input to that step. A difference is explained by a listed method difference, with its number recomputed, or becomes an issue with the number. An explanation found afterwards is marked as such.

## Result

Tests in `pypsa-gui/backend/tests/outside_comparison/`, and one page: the site-by-step table, both figures, and what was not compared.

## Packages (at most about 1,500 changed lines each, in this order)

| # | Content | Lines, estimate |
|---|---|---|
| 1 | Harness; published anchors: IEC 60909-4 network, TM 5-698-1 (if the app can express it) | 600 |
| 2 | Data centre: the 70 sets, sizing and hours short | 1,500 |
| 3 | Data centre: data sheet, load flow, short circuit | 1,200 |
| 4 | Island: sizing, dispatch, fuel check, load flow, NPV | 1,200 |
| 5 | Hybrid: dispatch, battery size, SAM | 1,200 |
| 6 | Export folders (part B, `appendix.md`) | 1,000 |
| 7 | The page | 200 |

The 60909-4 network passes by construction (the test is pandapower's own): it says nothing about the app and is not bank evidence until compared with the report. A second session reviews each package and recalculates one figure; you read the page. Test time: try-out 5 s, one full-year island solve 39 s; 2–4 minutes for all is a guess, and the 70 sets are not timed.

## Try-out (done, `tryout/`)

Made-up feeder, 6 hours, app against our equations in GLPK and OpenDSS: yearly cost 269,006.22 EUR and sizes 1.600 / 0.166 / 0.680 MW on both; NPV of cost −2,641,143 EUR on both; load voltage 0.985723 pu (3e-10 apart); losses 3.920 kW on both; diesel busbar 170.40295 against 170.40300 kW. All within the try-out's limits. It shows the way works, not that the app is right on real sites; the finance engine, short circuit, reliability and oemof on a site were not tried. Changes after the outside figures were committed are listed in `tryout/README.md`; limits unchanged.

**Not checked:** REopt.jl; HOMER and SAM file formats; whether PySAM covers the hybrid's contract; the TM 5-698-1 drawing.
