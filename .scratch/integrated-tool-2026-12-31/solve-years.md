# Several years: three ways, every engine (SOLVE-YEARS-1, SOLVE-YEARS-2)

Read on master 20b89ef806, 31 December 2026. Paths are under `pypsa-gui/backend/`. Tasks 93 to 103 build on this table; task 93 turns it into a test, so the table can't go stale.

## The three ways and today's settings

| The user's word | Expert term | Today's setting | Where |
|---|---|---|---|
| All years together | perfect foresight | `solve_strategy="full"` with investment periods | `models/schemas.py:1014`, `services/solver_service.py:538` |
| Stage by stage | myopic | `solve_strategy="myopic"`, `lf_aggregate_future=False` | `services/solver/myopic.py:74` (phase 1) |
| Stage by stage with a look ahead | limited foresight | `solve_strategy="myopic"`, `lf_aggregate_future=True`, with `lf_k_periods`, `lf_period_length_h`, `lf_cluster_method`, `lf_include_extreme` | `models/schemas.py:1022`, `services/solver/myopic.py:74` (phase 2: sample weeks of every later year) |

`solve_strategy="rolling"` is **not** one of the three ways. It cuts the hours of one year into windows and is refused with several years (`services/validation_service.py:1086`, `services/solver/assumptions.py:111`). It stays an Expert setting for one year ("Hours in windows").

With one year there is nothing to choose: "stage by stage" is refused (`validation_service.py:1117`) and would be the same solve.

## Engine by engine

"works" = runs and the result is the one asked for. "refuses" = stops with a text. "silent" = runs, but the result is not what the user chose, or part of it is missing, and only a small line or nothing says so.

| Engine or rule | All years together | Stage by stage | With a look ahead | Where |
|---|---|---|---|---|
| Least-cost plan (sizes and running) | works | works | works | `solver_service.py:1344`, `solver/myopic.py:589` |
| N-1 security in the plan (SCLOPF) | works; **refuses** when a line or transformer is in service in some years only | works; **silent** where a stage has nothing left to size: it was solved without N-1 (stored plans are marked) | works with scope "current period"; **refuses** scope "horizon" when the grid changes between years | `validation_service.py:776`, `:784`; `solver/solve_rules.py:72` |
| Load flow after the plan | runs; one result per stage is task 26 | **refuses** (`myopic_with_ac_pf`) | **refuses** | `validation_service.py:1187` |
| Load flow alone on a site in stages | refuses (it counted every branch in every year) | same | same | `solver/solve_rules.py:64`, `ac_pf_service.py:193` |
| Reliability loop (plan until the hours without supply reach the goal) | works | **refuses** | **refuses** | `adequacy/coupling_loop_runner.py:297` |
| Limit on energy not supplied (the loop's lever) | works | **refuses** | **refuses** | `validation_service.py:2433` |
| Sizing loop | **fails** at a site in stages with an error (master 20b89ef8; repair = CX-072); works at a site without stages | **silent**: always solves all years together, whatever the project says; one line under the result says so | **silent**, same | `adequacy/sizing_loop_runner.py:210`, `:683` |
| Sizing loop with linked sample days | works | refuses | refuses | `adequacy/sizing_loop_runner.py:166` |
| Sizing loop on a reduced year | **refuses any site in stages** | same | same | `adequacy/sizing_loop_runner.py:503` |
| Margin loop and reserve margin | works | works; **silent in the report**: only the last stage's margin is stored (a warning says so) | as stage by stage | `adequacy/margin_loop_runner.py:234`; `validation_service.py:2661` |
| Integrated design (goal, search, one result) | **refuses any site in stages** | same | same | `integrated_design/engine.py:633`, `integrated_design/reliability.py:401` |
| Limit on imported energy per year | works | refuses | refuses | `validation_service.py:2455` |
| Lowest renewable share | works | refuses | refuses | `validation_service.py:2488` |
| Carbon-free share | works | refuses | refuses | `validation_service.py:2533` |
| Firm power rule | works | refuses | refuses | `validation_service.py:2507`, `solver/firm_power.py:480` |
| Running without the grid (island rows) | **refuses any site in stages** (`solver/island.py:185`); with one year it works without N-1 | refuses twice: stages, and the way | refuses twice | `solver/island.py:185`, `:217` |
| Outage cases in the plan (`contingency_scenarios`) | works | refuses | refuses | `solver/contingency_dispatch.py:1150` |
| Grid connection with a fee per MW | works | refuses (each stage would size and pay the connection) | refuses | `commercial/connection.py:231` |
| Sizes fixed (running only) | works | refuses | refuses | `solver/fixed_sizes.py:145` |
| Converter and STATCOM sizes | works | works since issue 39 (older plans are marked) | refused over a part that spans years | `solver/solve_rules.py:170`, `solver/pcs_statcom.py:40` |
| A unit that can only be built in the first stage | works | **warning only**: nothing can be added after the first stage | same | `validation_service.py:1210`, `:1286` |
| Cost of the whole study | from the plan's own total | **partly missing**: `study_cost` gives no figure; the total comes from `cost_totals.py`; the plan's own total is the last stage's alone | same | `adequacy/solve_basis.py:118`, `results/objective_decomposition.py:235`, `routers/simulation.py:1634` |
| Cost of energy in the site report | works | **missing**, with a note | **missing**, with a note | `adequacy/eh_report.py:456` |
| Reliability simulation, short circuit, grid code, campus study | judge a finished design; they don't read the way | same | same | no reference to `solve_strategy` in `integrated_design/`, `adequacy/eh_readiness.py`, `adequacy/grid_readiness.py`, `gridspine_service.py` |

Not verified here, for task 93's test: the yearly CO2 limit (`solver/co2_cap.py`) and the investment limit per year (`solver/capex_budget.py`) under the two stage-by-stage ways. No check refuses them, and no test was found that proves them.

Corrections to what was assumed before this reading: the sizing loop does **not** refuse stage by stage, it ignores the choice (`:210` is a note under the result, `:166` refuses only the linked sample days). The reliability loop's refusal is at `:297`.

## Where a way makes no sense, and what the user sees instead

| Case | Why | Shown instead |
|---|---|---|
| One year | the three ways are the same solve | the choice is not offered: "One year: nothing to choose" |
| Sizes fixed (running only) | nothing is planned, so no year can wait for a later one; all three give the same running | no refusal: the years are calculated one after the other, and the page says "Sizes are fixed: each year is calculated on its own" |
| Reliability simulation, load flow, short circuit, grid code | they judge the design of each year, they don't plan | under the choice: "Checks use the sizes this way gives for each year" |
| A limit over several years together (one sum for all years) under stage by stage | a stage can't know what later stages will use | the limit must be given per year; the check names the field. (Today's limits are all per year.) |
| A yearly limit or goal with a look ahead | the stage being decided is exact; later years are seen on sample weeks only | allowed; the result says "later years estimated on n sample weeks" beside the limit |
| "Hours in windows" (rolling) with several years | windows don't carry the years' weights, later years shed load | stays refused; the three ways are the choice for several years |

Every "refuses" above that is not in this second table is a gap to close (tasks 95 to 99). The reason the code gives for most of them ("each window would get its own share") holds for windows of hours, not for stage by stage: there one solve is exactly one year, which is what `validation_service.py:2635` already argues for the reserve margin.

## The check before a run today (PRE-RUN-CHECK-1)

| Check | Where | In the one list (`flow_service.project_flow`) today |
|---|---|---|
| 49 checks of the plan's inputs, `POST /simulation/preflight` | `validation_service.py:3097`, `routers/simulation.py:1485` | yes |
| Start of the reliability study | `adequacy/eh_study_runner.py:424` | yes |
| Site readiness | `adequacy/eh_readiness.py` | yes |
| Study chain's state | `flow_service.py:1296` | yes |
| Assumed values, with "confirm" kept per value | `flow_service.py:1353`, `:1590` to `:1641` | yes |
| Integrated design: run check | `integrated_design/run.py` (`can_run`), `routers/integrated_design.py:234` | **no** |
| Reliability, sizing and margin loops: their refusals | `coupling_loop_runner.py:290`, `sizing_loop_runner.py:151`, `margin_loop_runner.py:234` | **no**: found only when the loop starts |
| Grid readiness | `adequacy/grid_readiness.py` | **no** (not named in `flow_service.py`) |
| Running without the grid | `solver/island.py:209` | through the 49 checks |

A warning never stops a run today (`flow_service.py:47`, "W3"). PRE-RUN-CHECK-1 changes that for unusual values: task 102.

## Decided on 31 December 2026
- Default way: all years together for now; the owner decides after task 94's table (SOLVE-YEARS-3).
- Unusual values: one button for all, "Confirm 5 and calculate"; the result names what was confirmed (PRE-RUN-CHECK-2).
- "Calculation settings" is its own page, before the page with the check (FINAL-SETTINGS-1).
- Later years' limits on sample weeks with a look ahead: allowed, with a note that they are exact only once that year is planned itself (coordinator).
