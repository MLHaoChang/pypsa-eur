# Outside comparison (OUTSIDE-CHECK-1): plan

**Goal.** Three sites, each checked against sources independent of the app, on what users run. The table below says what is compared on which site; the customer page prints it. Part A uses open tools and published cases now. Part B writes files for a later check with commercial tools.

## Choices for you (recommended first)

1. **Data centre: the shipped island rules** (`island_constraints`: reserve, stored energy, frequency; they size units). (a) Write them on both sides, from the stated rules: compares what users get; about 800 more lines (a guess), the largest single addition. (b) Switch them off on both sides: about 800 lines less; the page says the shipped setting was not compared.
2. **Third site.** (a) Hybrid independent-producer plant (`eh_ipp_hybrid`): the value is the chain from dispatch to money. Wind and solar are fixed at 60 and 41.7 MW, so only the battery is sized. (b) Hydrogen hub: tests electrolyser sizing; no published result found.
3. **Island data.** (a) Public Ouessant year: real load and weather, round-number costs, from a demonstration notebook, not a published design study. (b) The template's made-up week: faster, proves less.
4. **Outside sizing tool.** (a) oemof.solph + CBC: other model builder and solver. (b) Our equations + GLPK, as in the try-out: we wrote both sides. (c) REopt.jl: a more different method; needs Julia and inline PV data (not tried).
5. **Outside tools in the tests.** (a) Run once, store inputs, figures and script; tests run only the app. (b) Install them in CI: catches a changed tool; adds dependencies (one GPL).

## What is compared where

Each site goes from sizing to net present value. A step is left out only where it cannot apply.

| Step | Island microgrid | Data centre | Hybrid plant |
|---|---|---|---|
| Integrated run (the search users start) | compared with our count of all sets | compared, all 70 sets | not yet: its goal would be delivered energy (issue 41) |
| Sizing, dispatch | compared | compared | compared (battery; wind and solar are fixed) |
| Load flow | compared | compared | compared |
| Short circuit | compared (weak) | compared (weak) | compared (weak) |
| Reliability (hours short) | compared | compared | doesn't apply: no load |
| Net present value | compared | compared: yearly cash flows and NPV of cost, for the design the run chooses | compared (SAM) |

Load flow and short circuit are done on the design the integrated run chooses (hybrid: the optimised one). The app's finance engine is what is compared, not only its discounting function. Ouessant has no published network or outage rates: we write a data sheet with sourced typical values (not yet searched). Grid-code verdicts, the integrated run's own grid checks and the control strategy are not compared. No client data, nothing from the confidential data-centre issues.

## The integrated run

The integrated run (#3351, on master since 29 December) searches sets of whole units for the cheapest that reaches the reliability goal. Outside, we count **every set on offer** (data centre: 70 = 0–4 generators, 0–6 batteries, one or two transformers): cost of each with the outside solver, our own hours short, then the cheapest set reaching the goal (3 h a year at the data centre). The island gets its own sets and goal, fixed in its data sheet. These packages pin a commit; the data centre's wait until issue 47's first PR (#3541 before it) and issue 49 are live, because they change the dispatch users get.

**Hours short, so that the test can fail.** Both sides get the same outage data and are run twice: on the central values and on the bad-end values. Each time the app's figure itself is compared with ours, not with the app's wide range (0.05, 0 to 5.98 would accept almost anything). With batteries or a UPS, listing states is not exact: we use an exact chain in time (as `test_independent_benchmarks.py` does with a battery) where the state count allows it, else our own separate simulation, and the page says which. One set is timed first. Where a 2 % sampling error cannot be reached (likely hardest near 0.05 h), the table says "not compared"; the limit is not widened.

## Sources per step

| Step | App | Outside | How independent |
|---|---|---|---|
| Sizing, dispatch | PyPSA, linopy, HiGHS | choice 4 | the solver chain is separate; **the inputs and our reading of them are shared**; both are linear programmes, so a wrong method would pass |
| Load flow | pandapower, PyPSA | OpenDSS | solver separate |
| Short circuit | pandapower, IEC 60909 | OpenDSS with the standard's equivalent voltage source and corrected impedances (not tried) | network solution separate; correction factors from free descriptions of the sold standard: **weak** |
| Hours short | sampling engine | our exact chain in time or own simulation | fair: we write it; outage data shared |
| Money | own finance engine | PySAM (hybrid); our yearly sum (others) | good / fair |

The campus layout is drafted by the app. The outside side starts from a written data sheet (ratings, lengths, uk, impedances). Where a sheet value could only be copied from the draft, only the solver is independent, and the page says so.

## Fixed before the app is run

The shipped templates' results are already public in this repository. So each template gets slightly changed inputs (stated, for example load +7 %), the outside figures are committed, then the app is run. Allowed differences are never widened.

| Step | Figures | Allowed |
|---|---|---|
| Sizing, dispatch | yearly cost; size of each asset; energy by group of equal units; unserved energy | 0.01 %; larger of 0.5 % and 10 kW; 0.5 %; larger of 0.001 % of demand and 0.1 MWh |
| Load flow (peak, lowest-load, highest-export hour; same dispatch on both sides) | voltage; flow; losses | 0.0001 pu; larger of 0.1 % and 1 kW; 0.5 % |
| Short circuit | Ik''; peak current | 0.1 %; 0.1 %. A method difference that needs a larger limit gets its number, committed before the app runs |
| Hours short, unserved energy | exact against exact; sampled against ours | 1e-6 relative; within 3 standard errors (both sides' combined), each error at most 2 % of the value |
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
| 2 | Island: data sheet, sizing, dispatch, fuel check, load flow | 1,300 |
| 3 | Island: integrated run, hours short, short circuit, NPV | 1,400 |
| 4 | Data centre: island rules on both sides (choice 1a only), before the sets are counted: they change every set's dispatch and cost | 800 |
| 5 | Data centre: the 70 sets, sizing, hours short | 1,500 |
| 6 | Data centre, on the chosen design: data sheet, load flow, short circuit, cash flows and NPV | 1,400 |
| 7 | Hybrid: dispatch, battery size, SAM | 1,200 |
| 8 | Hybrid: data sheet, load flow, short circuit | 800 |
| 9 | Export folders (part B, `appendix.md`) | 1,000 |
| 10 | The page | 200 |

Total about 10,200 lines with choice 1(a), 9,400 with 1(b). Packages 1 and 2 (with the island's load flow) go first; packages 4–6 start only when issue 47's first PR and issue 49 (it replaces some of those rows) are live.

The 60909-4 network passes by construction (the test is pandapower's own): it says nothing about the app and is not bank evidence until compared with the report. A second session reviews each package and recalculates one figure; you read the page. Test time: try-out 5 s, one full-year island solve 39 s. Our outside count of the sets is not timed. The app's search itself, without grid checks, finished all 80 sets of the microgrid template over one year in under 50 minutes, with two other jobs running beside it (planning lead's figure, not re-run by me): too slow for every test run, so the tests may need a smaller set list or a slow-test mark.

## Try-out (done, `tryout/`)

Made-up feeder, 6 hours, app against our equations in GLPK and OpenDSS: yearly cost 269,006.22 EUR and sizes 1.600 / 0.166 / 0.680 MW on both; NPV of cost −2,641,143 EUR on both; load voltage 0.985723 pu (3e-10 apart); losses 3.920 kW on both; diesel busbar 170.40295 against 170.40300 kW. All within the try-out's limits. It shows the way works, not that the app is right on real sites; the finance engine, short circuit, reliability and oemof on a site were not tried. Changes after the outside figures were committed are listed in `tryout/README.md`; limits unchanged.

**Not checked:** whether the app can draft a campus layout for the hybrid plant and the island, or run the integrated run on the island; REopt.jl; HOMER and SAM file formats; whether PySAM covers the hybrid's contract; the TM 5-698-1 drawing.
