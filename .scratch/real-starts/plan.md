# Process units planned with real starts and stops (E1-30, part 2)

Status: GO from GK A on 764433ba (23 December), with the rulings at the end. OK from GK finance on b09e6428 (23 December), with the points at the end

The issue and GK A's measurements are in `.scratch/engine-check-2026-12-22/issues/e1-30-*.md` on the coordinator's branch. E1-32 (ramp rows) lands first; without it a unit with a ramp limit starts at too high a load.

## What changes for the user

- A plan with process units (ammonia synthesis, for example) is made with units that are on or off. Today they may run "half on", below their minimum load.
- The comparison site of the investment case is solved the same way as the plan, always.
- Prices stay available.
- If the exact plan isn't found in time, the app says so and gives the size of the possible error.

## How it works today

| Place | Today |
|---|---|
| `process_uc.planning_uc_mode` | `auto`: relaxed; `binary` as soon as any other unit is on/off; no commitment at all on a full year or a long window |
| The user's solve and the comparison site | both through `solver_service.run_simulation`, so one change covers both |
| The study's solves | `sizing_loop_runner.inner_uc`, which uses the same `plan_uc` and `full_solve_uc` |
| Prices after an on/off solve | PyPSA writes 0; `harness/solve_validity.mip_price_limit` withholds them |
| Precision | `mip_gap` 1 %, no time limit |

## Steps

1. **`auto` means real starts** in `planning_uc_mode`. The relaxed method stays as a setting (`linearised`) and as the fallback.
2. **Prices from a second solve.** After the on/off solve, fix every on/off and whole-number variable at its value and solve the same model once more as an LP. Sizes stay free, so every row of the first solve (reserve, wear, CO2, commercial terms) still counts and the price recovers a new asset's cost as it does today.
   - Tried on a small case (`fixed_starts_prototype.py`, minimum load above demand): cost 4,140.83 in both solves, same sizes, 4,005.90 when relaxed. Prices 0 after the first solve, real after the second; the PV's income at those prices equals its capital cost (1,525.83).
   - The applied record gets `prices: fixed_starts`, and `mip_price_limit` lets those prices through. Without the second solve they stay withheld.
   - What it means, in the words of the results: "Price of one more MWh while the plants' on and off hours stay as planned. It leaves out the cost of starting a plant."
   - Readers all ask one gate, `solve_validity` (`mip_price_limit`, `solved_price_limit`), so the change is made there. They are listed under "Who reads prices".
3. **One place for both.** The two solves and the fallback are one function, called by `run_simulation` and the study's inner solve.
4. **Precision** 0.1 % where process units exist, 1 % elsewhere as now. The reached gap is stored and shown with the cost.
   - A value the user set stays. Today a project stores 1 % whether or not someone chose it. So the setting becomes "automatic" with a marker for a chosen value; a stored 1 % without the marker reads as automatic, any other stored value as chosen.
5. **Fallback.** It applies when the time limit is reached, or the solver returns no plan with real starts.
   - The solver has a real plan, but not to 0.1 %: use it and state its gap (question 1). This is still the same method.
   - It has none: solve today's sizes with real starts. If that finishes, it is the plan, with its gap to the lower limit (the higher of the relaxed cost and the solver's own bound).
   - That fails too: today's relaxed plan, with the gap "not known", never 0. Then the user reads: "This plan lets process units run below their minimum load, because no plan with real starts was found within the time limit. How much more real starts would cost is not known."
   - Before the solve is refused as impossible: a site that has no solution with real starts but has one without gets the fallback too, and the text says that no plan with real starts exists. That can be true of a comparison site.

   **What happens to the other solves:** a difference is only ever taken between two solves of one method.

   | Falls back | Then |
   |---|---|
   | The study's main solve | every solve of that study uses today's method |
   | A comparison solve or a sizing step of the study | the plan is solved once with today's method too, and that one difference uses the pair; its row says so |
   | The plan of the investment case is relaxed | the comparison site is solved relaxed too |
   | Only the comparison site has no real plan | the case is withheld, with the reason; the plan is not planned again |

   The report line on the check is in this PR; see "The line in the study report".
6. **Old results** of projects with process units read as out of date (`solve_rules`, #3161), only those.
7. **The start and stop check** has nothing left to check after a real-start plan. It stays for the fallback and for a full year.

## The line in the study report

Needed where a plan falls back, or has no commitment (a full year). Today the check's result is served by `GET /api/results/process_uc_check`, but the report never mentions it, and it is gone after the project is reopened. GK A's 7 conditions:

1. Five separate states: passed, flagged, not verified, exact (planned with real starts), no process unit. Not verified never reads as passed. A plan without commitment says that only sampled weeks were checked.
2. The result is stored in the report.
3. EUR and tonnes first, not the percentage. The figures are weighted to the whole period and discounted; the text says so. A share of the study's cost only once both are shown to use the same weighting.
4. A flag neither fails the study nor changes its cost. It says that the cost leaves out what real starts and stops add in the checked window.
5. The tables of the frontier, levers, redundancy, data-centre planning and front say when their costs come from a plan that was not checked. Read from the "not run" status that `uc_check=False` stores.
6. A study without process units keeps its report unchanged. An older report says that the check was not recorded.
7. Tested on `eh_ammonia_staged` through the real study, with the flagged period named. With real starts as the default this test asks for today's method.

## Who reads prices

- Through the gate already: price charts and digests, cost of hydrogen and of ammonia, asset economics, economics by carrier, carrier figures, headline figures, compare (prices and economics), the study's report, findings and explanations, the Excel sheets, checked chat answers.
- Naming the price without the gate in the same file, to be read one by one before coding: `routers/projects.py`, `services/economics.py`, `services/checked_charts.py`, `services/dispatch_status.py`, `services/results/load_frames.py`, `services/ac_pf_service.py`, `services/not_kept.py`, `services/user_timeseries.py`. Most only store or clear the table. A test then lists the allowed readers, so a new one can't skip the gate.

## Order and run time

- After E1-32 (ramp rows). Without it the ammonia example's comparison site can never start its plant.
- Run time is measured for the whole study on `eh_ammonia_staged` and `eh_concentrator_staged` at 0.1 %, with the second solve. Known so far, by GK A, for one plan: 2 to 2.5 minutes at 0.01 %, 7 minutes at 1 %. The time limit of one solve follows from that.
- Reviews: GK A, second pass, UX, GK finance.
- GK finance's answer on the IRR is needed before the merge.

## Tests, first

- By hand: a unit whose minimum load is above demand; cost, on/off hours and prices worked out on paper.
- Prices: the second solve's cost equals the first's within the gap; a new asset's income equals its cost.
- The study, the user's solve and the comparison site give the same method in the record; each row of the fallback table has its test.
- A chosen precision stays; a stored 1 % without the marker becomes 0.1 % only with process units.
- A time limit of almost 0 gives the fallback with its gap, never a failure or silence.
- No process unit: nothing changes, to the last digit.
- Nine examples before and after: plan cost, cost of ammonia, NPV, sizes, run time. Seven must not move.

## Not in this package

- A full year of 8,760 hours: relaxed commitment did not finish in the time allowed before, so real starts need a measurement first. Until then the plan has no commitment, as now, and says so. Measuring it against the 24 h limit is my first follow-up. The long window (`is_window_base`, `eh_concentrator_staged`) is in this package.
- Rolling and year-by-year (myopic) solves use `auto` too. Each window then becomes an on/off solve; prices per window need the same second solve. Included only if step 3 fits them unchanged, otherwise the next PR.

## Questions

For GK A:
1. Step 5, first case: use the solver's own best plan with its gap (recommended: it is a plan that can really be run), or always go back to today's method, as the issue's order reads?
2. Should step 2 also serve plans that are already on/off today, such as those with gas turbines? Recommended: yes, their prices are withheld now. It changes more projects, so it can be a second PR.
3. Step 4: is reading a stored 1 % as "automatic" right? Someone who chose 1 % on purpose would get 0.1 % once, and can set it again.

For GK finance:
1. The NPV is a difference of two solves, each 0.1 % off at most. Is showing that possible error next to the NPV enough, or do you want a tighter gap for the investment case?
2. The comparison site of `eh_ammonia_staged` can't run in 2027 at all (minimum 2.67 t/h, delivery 2.08). The IRR of 219 % or 532 % follows from that. Should the app withhold the IRR and say why, until you have ruled?
3. Prices leave out starting and minimum-load cost. Is that acceptable for income priced at these prices, if it is said?

## Rulings of GK A, 23 December

Questions: (1) use the solver's own plan with its gap; above 2 %, also solve today's sizes with real starts and keep the cheaper real plan. (2) Plans with gas turbines only: second PR; one with a process unit too takes the new path now. (3) Measure first, set the time limit from the number of solves in the whole chain inside 24 h, and record when it was reached.

Conditions:

1. The window base is in this PR (`eh_concentrator_staged`), measured at 0.1 %. Only the full year waits for its measurement, as the first follow-up.
2. Better fallback: today's sizes with real starts are a real plan. If that solve finishes, it is the plan. The relaxed plan is used only when this fails too; without an upper limit, say so. Lower limit: the higher of the relaxed cost and the solver's bound.
3. If the plan is relaxed, the comparison site is solved relaxed. If only the comparison site has no real plan, the case is withheld with the reason. A stored plan is never planned again unasked. This replaces the last row of the fallback table.
4. A cost difference smaller than both gaps together decides nothing in a ranking: say so, or solve those options more tightly.
5. The second solve may not cost more than the first (beyond tolerance). If it fails or differs, prices stay withheld and the plan stays. Dispatch, sizes and prices come from the same solve. The shown gap is from the first solve's bound, in % and EUR.
6. A price also leaves out units bought in whole numbers. List every reader and what it then says.
7. Rolling and year-by-year solves: real starts with prices, or exactly today's method.
8. List every caller of `run_simulation` and `full_solve_uc`, its number of solves on both examples, and the time.
9. More tests: the comparison site keeps the plan's method in all three outcomes; a set `mip_gap` or `process_uc` stays; a unit with a ramp limit starts at its minimum load.
10. Checks before and after through #3244's comparison tool, if landed.

Expected plan costs of `eh_ammonia_staged` on master 4b07bcfc: 124,581,903 today, 126,622,455 with real starts, 128,489,859 with today's sizes and real starts.

Stored 1 % without the marker reads as automatic: yes, with the precision used shown beside the cost.

Callers of `run_simulation`: `routers/simulation.py`, `services/solve_queue.py`, `services/results/baseline.py`, `services/ic_sensitivity.py`, `services/study_chain/bundle_chain.py` (`_run_planning`), and in `services/adequacy/`: `eh_study`, `sweep`, `frontier`, `levers`, `redundancy`, `dtc`, `coupling_loop_runner`, `margin_loop_runner`. `full_solve_uc`: `solver_service` and `sizing_loop_runner.inner_uc`. The sensitivities use the method of the case they vary. Still to add: the number of solves and the time on both examples.

## Rulings of GK finance, 23 December

1. **Precision.** The plan and the comparison site of an investment case are solved to 0.01 %. If the time limit comes first, use what is there and show its gap. The possible error is called "about", never "at most": the NPV also counts price growth, its own rate and tax. If it reaches past zero, the case says that it does not decide whether the project pays.
2. **Comparison site.** It stays the site as it stands today.
   - `eh_ammonia_staged` gets an ammonia tank that is already there, about one day of delivery in 2027 (about 50 t, 258 MWh) at the start, marked assumed. Check that the comparison site then runs in 2027; otherwise the smallest size that is enough goes to finance. In with or before the real starts, nine examples before and after.
   - Every project: if the comparison site can't run a plant it has in some period, the case names the plant, the period and why, and says that the savings include this.
   - IRR: not withheld for being high. If the first payment is below 10 % of all investment, a note stands beside it: "The first payment is only 3 % of the investment; savings pay for much of the rest. The IRR says little here; use the NPV." Finance asks the owner whether to hide the number instead.
   - The case is withheld when only the comparison site has no real plan.
3. **Prices without the cost of starting** are acceptable, if said. No cash line of the case is priced at them without saying so on the line. The cost of ammonia and of hydrogen holds the plant's own starting and stand-by cost as a cost line.
   - Later the same day: 50 t confirmed. The IRR note needs both: the first payment is below 10 % of all investment, and the IRR falls by more than a quarter of itself without the net cash of the first operating year (or can't be worked out without it). Tests: 24.9 % to 23.0 % no note; 316 % to 34 % a note; a single payment never.
4. **In the PR:** NPV, IRR and both solver costs of all nine examples before and after; the yearly cash of the ammonia case before and after, with the reason for each year that moves; seven examples unchanged to the cent.

## The ammonia example's existing tank

The comparison site, real starts at 0.01 %, corrected ramp rows (`tank_size.py`, today's sizes of what exists):

| Tank already there | Cost, m EUR | 2027: plant on, h of 168 | Made, t a week | Bought, t a week | Solve |
| --- | --- | --- | --- | --- | --- |
| none | 236.31 | 0 | 0 | 350 | 8 s |
| 14 t | no plan proven in 135 s | | | | |
| 17 t | 205.52 | 125 | 344 | 6 | 40 s |
| 25 t | 204.27 | 128 | 350 | 0 | 12 s |
| 50 t | 201.94 | 115 | 340 | 10 | 19 s |

By hand: the plant stays off for at least 8 h and delivery takes 2.08 t/h, so about 17 t is the least. 2030 and 2035 are the same in every row. Today's method with no tank runs the plant below its minimum in all 168 hours of 2027.

With the 50 t tank, measured by GK A on the whole case: NPV before tax 55.5 m EUR with today's method and 56.2 with real starts (without the tank 61 and 87); IRR 20.7 and 19.9 %; ammonia 400 and 410 EUR/t. The PR shows the tank's effect and that of real starts separately.

## Building on #3254 (GK A, 23 December)

- `run_simulation(uc_check=False)` leaves out the start and stop check in comparison solves. A plan with real starts records no check. After a fallback the study's main solve runs it and the study's comparison solves leave it out.
- Exception: the investment case's comparison site runs it after a fallback, since its result is the measured gap.
- #3254's release note says the ammonia study takes about half as long. With real starts that is no longer true: this PR's release note states its own measured run time.
- CI's browser journey of `eh_ammonia_staged` allows its study 300 s (`SHORT_BUDGET_S` in `pypsa-gui/frontend/scripts/template-journeys.mjs`). Master: about 165 s on a normal GitHub machine, 289 to over 300 s on a slow one (about 1.8 times as long). So the study needs to stay under about 165 s on a normal one. Measure before landing, after `npm run build` and with `PYPSA_COMPOSER_PYTHON` set: `node scripts/template-journeys.mjs --mode short --template eh_ammonia_staged`. Also `eh_concentrator_staged` (275 s on a slow machine). Coordinator: measure both before the PR opens, and tell the coordinator before touching the limit. The study's method is not weakened to fit it.
- The IRR note for a small first payment is built by another session, not here (coordinator, 23 December). The existing tank lands before real starts become the default.
- GK A, 23 December: #3259 also corrects the ramp rows of relaxed plans, which the fallback and the comparison use (ammonia, relaxed: 115,678,228 to 115,672,441 EUR). Final figures only after #3259 has landed. With its present rows the ammonia plan with real starts and sizes chosen again costs 117,873,543 EUR at a gap of 0.01 %.
- #3266 (the existing tank) sets the ramp limits aside in `test_the_site_as_it_stands_runs_the_plant_in_2027_only_with_its_tank`: take that line out here. Whichever of #3266 and #3259 lands second runs `test_sized_design_solved.py` again.

## The 24 hours (29 December)

One clock: `run_deadline.one_run` (#3396). `process_uc.one_study` joins it and counts the solves that can still come. The main plan has its hour, the others an equal share of the rest.
