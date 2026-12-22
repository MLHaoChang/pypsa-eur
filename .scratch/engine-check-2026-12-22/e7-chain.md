<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E7 — The chain

State: **done, reported.** Master 0f35efbb. Harness: `harness/e7_lib.py` (client), `e7_order.py` (steps started too early), `e7_chain.py` (all steps in order, every reader dumped), `e7_lole.py` (enumeration), `e7_ledger.py` (element by element), `e7_change.py`, `e7_diff.py`, `e7_stuck.py` (change test), `e7_copies.py`, `e7_loop.py`, `e7_back.py`, `e7_grid_money.py` (the way back), `e7_sources.py`.

Projects: `eh_ipp_hybrid` (ipp), `eh_datacenter` (dc), `eh_microgrid` (mg), as shipped, site at 52 N 8 E.

## Findings

| # | Rank | Finding |
|---|---|---|
| [E7-01](issues/e7-01-power-flow-crash-marks-the-solve-failed.md) | C | The AC power flow crashes on dc and mg, marks the solve failed and blocks the workbook |
| [E7-02](issues/e7-02-screening-ignores-the-connection-link.md) | A | The reliability screening ignores the connection link: 0.0 against 138.55 h/yr on mg |
| [E7-03](issues/e7-03-out-of-date-never-clears.md) | B | After an edit of a load, PV or wind unit, "out of date" never clears |
| [E7-04](issues/e7-04-library-costs-of-2025-read-as-2030-money.md) | A | Power producer: 2025 equipment prices spent as 2030 prices; IRR 9.58 % against 8.54 % |
| [E7-05](issues/e7-05-copies-lose-the-grid-model-and-its-cost.md) | B | Save As and scenario copies lose the grid model and 6.8 m EUR of equipment |
| [E7-06](issues/e7-06-margin-loop-refuses-the-microgrid.md) | C | Neither planning loop can repair the microgrid's shortfall as shipped |
| [E7-07](issues/e7-07-campus-file-calls-every-value-assumed.md) | B | The grid model marks every value "assumed", also the solve's results |

Known, not filed again: the server process ended when a report was made while a campus study ran (matches #3122); opex differs between report and workbook (shared walk 12); out-of-date not marked everywhere (shared walk 17).

## (a) Started before the first solve

| Step | ipp | dc | mg |
|---|---|---|---|
| Any run without a site location | refused, names the location | same | same |
| COPT screening | nothing (204) | **a figure, 0.066 h/yr, without the units still to be sized and without a note** | **a figure, 0.0 h/yr, same** |
| Campus draft, campus run | refused, names the solve, then the draft | same | same |
| Control strategy | "not run", names the campus study | same | same |
| Investment case | refused, `not_solved` | same | same |
| Business case | refused, names its inputs | same | same |
| Workbook | refused, "nothing has been solved" | same | same |
| Report | refused, "nothing to report on" | **made**: each study chapter says that no study was run, but the screening chapter prints the 0.066 h/yr as a normal result (E7-02's figure, with units still to be sized) | **made**, same, 0.0 h/yr |

**Order in Guided and Expert.** Guided has Start, Site, Goal, Results, Improve. Only Improve is closed until the study has run; Results opens and says "not run yet" (`frontend/src/pages/hubDesign/flow.ts`, read, not clicked). Expert's ten sections (`services/flow_sections.py`) are all open; the first eight show complete, warning or not needed. In both, the refusals in the table above do the stopping.

## (b) Hand-offs, in the order of the owner's integrated design

Goal, design, investment, grid check, one result. "Holds" means both sides gave the same number in the runs.

| Stage | Quantity | From, to | Both sides | Verdict |
|---|---|---|---|---|
| 1 Goal | Outage goal 3 h/yr | goal, hub study | 3.0 h/yr, marked "default" | holds |
| 1 Goal | Outage hours against the goal | plan, screening | microgrid 0.0 shown, 138.55 right | **E7-02, A** |
| 1 Goal | Shortfall back to the plan | hub study, planning loops | microgrid: neither loop helps; data centre: "met" at 1.25 h/yr beside 44.4 h/yr | **E7-06, C**; asset-investment 09 |
| 2 Design | Sizes and connection | solve, hub study | 27.0 MW and 0 MW off grid; 80.667 MW and 40 MW | holds |
| 2 Design | Yearly cost | solve, hub study | 3 473 806.33 and 49 382 975.22 EUR | holds |
| 3 Investment | First investment | solve, investment case | 122 241 220 x 1.05 contingency = 128 353 281 EUR | amount holds; money year: **E7-04, A** (owner decisions MONEY-YEAR-2 and -3, being built) |
| 3 Investment | Revenue and O&M, first year | solve, investment case | export 16 453 689, contract settlement -376 700, O&M 1 507 537 + 23 278 + 85 895 = 1 616 710 EUR | holds |
| 3 Investment | NPV and IRR | cash flow lines, headline | by hand 12 888 499 EUR and 7.987 %; 36 181 600 EUR and 9.581 % | holds |
| 4 Grid check | Unit sizes | solve, campus file | every built unit, load, tie and feeder of the microgrid (11 of 13) and data centre (12 of 15); left out are the supply behind the connection and units built at 0 MW | holds; sources: **E7-07, B** |
| 4 Grid check | Battery energy | solve, campus file | 7.519 MW x 4 h = 30.077 MWh; UPS 40 MW, 10 MWh | holds |
| 4 Grid check | Grid equipment | grid run, investment case | 6 800 100 EUR | holds; lost in copies: **E7-05, B** |
| 5 One result | A change, then every step again | all | equals a new project, every figure | holds; mark: **E7-03, B** |
| 5 One result | Power flow after a solve | solve, workbook | a crash marks the good solve failed | **E7-01, C** |

After grid equipment is bought: the data centre's NPV, after-tax IRR and cost per MWh go blank until a write-off class is set per item; the power producer's whole case is refused (2025 against 2030 money). Both say why.

## (c) Change test: the microgrid's solar unit from 12 to 6 MW

| Moment | Say they are out of date | Say nothing, and show the old figures |
|---|---|---|
| Edited | project flow, hub study, Monte Carlo, FMEA, investment case, load flow, workbook (refused) | `status` reads "fresh"; costs, prices, energy, screening, grid results. Known: walk 17 |
| Saved | also the grid results | the same |
| Solved again | hub study, Monte Carlo, FMEA, grid results | the investment report is removed, not marked |
| All steps again | the project flow and the hub study stay "stale" (E7-03) | |

After all steps again, **every figure equals** that of a new project that had 6 MW from the start.

Undo gives every figure back. The solve reads "fresh" again; the hub study, Monte Carlo and FMEA stay "out of date" (safe side).

| Copy | Keeps | Loses |
|---|---|---|
| Export and import | plan, hub study, campus file, equipment, reports, investment report | grid results tables and run settings, Monte Carlo |
| Save As, scenario | plan, hub study, reports, investment report | also the campus file and the equipment (E7-05) |

## (d) The way back

| Shortfall found late | Reaches the plan? | Reaches the money? |
|---|---|---|
| Island battery short of reserve (microgrid, 6 MW solar: 4.41 MW) | "Apply" is refused with the reason: island constraints are off in this template. Turned on, the next solve builds 2.36 MW of battery and no cut is left | yes: 6 218 750 to 6 544 840 EUR a year |
| Outage hours above the goal, microgrid | no, both loops refuse or cannot help (E7-06) | after E7-06's workaround, yes |
| Outage hours above the goal, data centre | the loop reads "met … the certified plan" at 1.25 h/yr; the hub study fails the same plan at 44.4 h/yr. Known: asset-investment 09, the loops do not sample feeders inside the hub and carry a note | nothing to buy |
| Grid equipment needed | does not change the plan | yes, after the investment case is run again; it is marked out of date until then |

## (e) Chain tests

`pypsa-gui/backend/tests/test_engine_chain.py`, one per use case; expected values come from the saved network file.

| Test | Holds | Time here |
|---|---|---|
| Power producer | sizes in the campus file; first investment; first-year money against the solve's objective; IRR by hand; one edit marks the case and the grid run | 30 s |
| Data centre | sizes, connection and cost in the hub study; the grid equipment's cost in the investment case, to the euro | 73 s |
| Microgrid | changed and rerun equals new; outage hours not below the only feeder's own | 104 s |

Each hand-off broken on purpose failed its test: contingency left out; battery 10 % smaller in the campus file; grid equipment at half price. The faults E7-01 to 06 are not asserted.

## Input sources (SOURCE-FLAG-1), at the hand-offs

| Input that does not come from the step before | Source | Shown? | Can be changed? | Survives? |
|---|---|---|---|---|
| Library costs, in the investment case | library, money of 2025 | on the asset, not in the case (E7-04) | yes | yes |
| Contingency 5 %, price growth 2 %, phasing 40/60 | template | nine inputs without a mark: E5-13 | yes | yes |
| Values the campus draft adds | default or calculated | all read "assumed" (E7-07) | yes | export and import only (E7-05) |
| Grid run settings: N-1, margin 20 %, code profile | default | in the run's settings | yes, per run | no copy keeps them (E7-05) |
| Prices of grid equipment | library, money of 2025 | in the case's About sheet | yes | with the campus files |
| Outage goal 3 h/yr | default | the goal is marked "default" | yes | yes |

## Not checked

Guided and Expert were read in code and driven through the API, not clicked. The staged templates and the hydrogen hubs were not run. Snapshots: read in the table of contents, not run.
