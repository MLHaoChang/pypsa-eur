# Process units planned with real starts and stops (E1-30, part 2)

Status: needs-review (GK A, GK finance)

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
   - Results say what such a price leaves out: the cost of starting a unit and of keeping it at minimum load.
3. **One place for both.** The two solves and the fallback are one function, called by `run_simulation` and the study's inner solve.
4. **Precision** 0.1 %, and the reached gap is stored and shown with the cost.
5. **Out of time.**
   - The solver has a real plan, but not to 0.1 %: use it and state its gap.
   - It has none: today's method. The relaxed cost is a lower limit; the same sizes with real starts give an upper limit. The difference is the measured gap.
   - The comparison site then uses the same method as the plan. If either falls back, both do.
6. **Old results** of projects with process units read as out of date (`solve_rules`, #3161), only those.
7. **The start and stop check** has nothing left to check after a real-start plan. It stays for the fallback and for a full year.

## Tests, first

- By hand: a unit whose minimum load is above demand; cost, on/off hours and prices worked out on paper.
- Prices: the second solve's cost equals the first's within the gap; a new asset's income equals its cost.
- The study, the user's solve and the comparison site give the same method in the record; a fallback in one changes both.
- A time limit of almost 0 gives the fallback with its gap, never a failure or silence.
- No process unit: nothing changes, to the last digit.
- Nine examples before and after: plan cost, cost of ammonia, NPV, sizes, run time. Seven must not move.

## Not in this package

- A full year of 8,760 hours: relaxed commitment did not finish in the time allowed before, so real starts need a measurement first. Until then the plan has no commitment, as now, and says so. A measurement against the 24 h limit is my first follow-up.
- Rolling and year-by-year (myopic) solves use `auto` too. Each window then becomes an on/off solve; prices per window need the same second solve. Included only if step 3 fits them unchanged, otherwise the next PR.

## Questions

For GK A:
1. Step 5, first case: use the solver's own best plan with its gap (recommended: it is a plan that can really be run), or always go back to today's method, as the issue's order reads?
2. Should step 2 also serve plans that are already on/off today, such as those with gas turbines? Recommended: yes, their prices are withheld now. It changes more projects, so it can be a second PR.
3. The time limit of one solve: I propose to measure the examples first and set it from that, inside the 24 h for the whole chain.

For GK finance:
1. The NPV is a difference of two solves, each 0.1 % off at most. Is showing that possible error next to the NPV enough, or do you want a tighter gap for the investment case?
2. The comparison site of `eh_ammonia_staged` can't run in 2027 at all (minimum 2.67 t/h, delivery 2.08). The IRR of 219 % or 532 % follows from that. Should the app withhold the IRR and say why, until you have ruled?
3. Prices leave out starting and minimum-load cost. Is that acceptable for income priced at these prices, if it is said?
