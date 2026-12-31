# 05: The sizing gives battery cells 25 years, the finance step 7 to 12

Status: needs-info; partly done (#3213), checked 2026-12-30; left: The app never names a piece of equipment whose addition lowers the profit after tax, and does not show per battery the wear by the curve beside the wear charged (only a warning flag).

Found while explaining the table of REAL-RATE-1 (issue 01). Not caused by it: on master since battery wear was switched on in the finance step (DC45-DEGR-ON-1). A lower real rate makes batteries cheaper in the sizing, so it shows more.

- Sizing: a battery's yearly cost spreads the cells over their stated life (`inv_energy_lifetime`, 25 years) and charges nothing for cycling in the hydrogen hub (`marginal_cost` 0). The hybrid plant charges 2 EUR/MWh discharged (`BESS_THROUGHPUT_EUR_PER_MWH`).
- Finance step: `services/finance/degradation.py` counts the cycles of the solved week and lets the cells last until 80 % state of health: 10 years in the hydrogen hub (388 cycles a year), 7 in the hybrid plant, 12 in the staged data centre. It then buys the cells again.

So the sizing buys batteries the finance step counts as a loss. Sized again with the finance step's own cell life (one run each, on `6590ef4e`):

| Template | Cells 25 years: battery, NPV after tax | Cells at the wear life: battery, NPV after tax |
|---|---|---|
| hybrid plant | 46.8 MW, EUR 8.81 m | 7 years: none, EUR 28.75 m |
| hydrogen hub | 2.1 MW, EUR -3.41 m | 10 years: none, EUR -2.07 m |

Wind and solar are 60 and 41.67 MW in both hybrid runs. So its battery already loses EUR 15.9 m on master (12.89 against 28.75), and EUR 19.9 m with issue 01. With cells that last 25 years it would only just pay (29.33 against 28.75).

Limits: the wear life depends on how hard the battery is cycled, so a small, lightly used battery may still pay; one run at a fixed life does not find it. The wear curve is a generic placeholder ("assumed" in the report).

## Options

1. The sizing charges for wear: cost of the cells per MWh cycled, from the same curve, and the stated life stays the upper limit. One solve, and the plan itself cycles less. Double counting between the yearly cost and the wear charge has to be excluded.
2. Solve, take the wear life, solve again until it settles. Same curve, no new cost term, two or more solves; it can jump between "battery" and "no battery".
3. Name it only: a line beside the result when the wear life is shorter than the life the sizing used.

Engine work for GK A2 and GK finance; its own PR.

## GK finance (3), 22 December: a fault; option 1, as its own plan to them and GK A2 (14)

1. No double charge. Wear is calendar plus cycling and the stated life is only the upper limit, so the yearly cell cost is the larger of the cost at the stated life and the cost at the wear life, never the sum. Two lower bounds on one cost variable may do this in one linear solve.
2. The hybrid plant's 2 EUR/MWh is replaced or explained, not added to.
3. Wear grows faster than depth (exponent 1.5): state the error of a straight-line charge.
4. After the solve, compare the life the sizing implied with the finance step's life and name a difference.
5. The curve stays marked assumed.

## Plan, 22 December (sent to GK finance (3) and GK A2 (14); nothing built)

With E the cells in MWh, T the MWh discharged a year, c the cell price and r the real rate:

- Life by the finance step's curve: 1/life = x = (calendar fade + cycling fade) / end-of-life fade, where the cycling fade is proportional to T / E.
- Yearly cost of the cells: E · c · annuity(r, 1/x). The annuity is convex in x, so this cost is convex in E and T together, and each tangent is a linear row in E and T.
- One new variable per battery, W ≥ 0: the yearly cost above what the stated life already charges. Rows: W ≥ tangent(E, T) − E · c · annuity(r, stated life), at lives of 15, 10, 7, 5 and 3 years. `capital_cost` stays as it is, so the total is the larger of the two costs, never the sum. One linear solve.
- Error of the tangents: 0.3 % at most for lives of 3 years and more (`table/wear_lines.py`).
- Error of the depth: the rows charge every MWh as a cycle of full depth. The cycling part is 2 % too high at the hub's depth of 0.956, 12 % at 0.8, 41 % at 0.5. It is never too low, so it holds back shallow use. Cells split into depth layers would remove this; not in the first version.
- Hybrid plant: its 2 EUR/MWh goes to 0, because the rows now charge the wear.
- Curve: `GENERIC_LFP` from `services/finance/degradation.py`, one source for both steps, still marked assumed.
- Scope: extendable batteries with priced cells. An existing battery at zero cost has no W. A battery of fixed size with priced cells gets W in a full solve, so its use is charged.
- After the solve: the life the sizing implied beside the finance step's life, with a named difference.
- W is shown as its own cost line wherever the objective is broken down; the cost rows add up to the objective.

Tests first: hub and hybrid plant fail today (implied life 25 against 10 and 7); a hand case of one battery with a known T and E; W is 0 when the stated life binds; no double charge; W per investment period; objective equals the sum of the rows; the sizing loop charges the same as the plain solve; a network without priced cells has an unchanged objective and model.

## GK A2 (14) on the plan, 22 December: GO for the method, eleven conditions (read at `cc46f6cb`)

GK finance (3) judges the cost side. Answers: (a) all four paths and every solve that is compared with one of them; (b) T = sum of `objective` weight x discharge / dispatch efficiency (as `finance_case._cycling`), not the generator weights; (c) no depth layers in the first version, with condition 5.

1. List every solve path here with "has W" or why not: full, sizing loop, reliability investment, myopic (planning and operation), rolling horizon, operational gap, island study, island survival, outage sweeps, frontier, front and levers. Two solves whose costs are subtracted treat W the same. A path without W says so in the user's result.
2. W follows the horizon scaling of `capital_cost`, the objective scale and the period weights. Test: 168 h against the same week repeated to 8,760 h gives the same yearly W and battery.
3. W uses the cells' share of `capital_cost` with the same c and r. One typed figure, or cells without a price: no W, and the result names the battery.
4. Curve and replacement rule are read where the finance step reads them. `replacement_rule` "fixed": no W.
5. After the solve, count cycles by depth and show per battery the wear charged, the wear by the curve and both lives. Charge more than 10 % above the curve's: say the battery may be too small for this reason.
6. The finance life is whole years, so the sizing charges more even without a depth error: 7.4 % for 9.13 against 10 years, 12.4 % for 6.1 against 7. Name it here and in the text; report a difference of lives only beyond one year.
7. Add a tangent at the stated life (1/25): without it the error is 0.9 % at 24.5 years. Below 3 years the lines stay under the true cost: name the battery if its solved life is shorter.
8. W is not cash: never in the finance case, the bill or a payback. List every reader of `objective` with what it does with W. Test: the NPV of an unchanged dispatch is the same with and without W.
9. Prices at the battery's bus contain wear: say so where prices are explained.
10. Networks without priced cells: model and objective byte-identical.
11. Before and after for all nine templates (battery size, objective, W, both lives, NPV), to the owner through the coordinator as a choice before the merge.

Own PR after PR A, reviewed by GK A2 (14).

## Every path that solves (condition 1), 22 December

`battery_wear.wrap_lp` sits in `solver_service.build_lp_chain`, so every caller of `run_simulation` has W.

| Path | W | Why, and what is compared |
| --- | --- | --- |
| Full solve, single and several periods, security constrained | yes | `build_lp_chain` |
| Year by year (myopic), sizing and dispatch-only years | yes | same chain; the record keeps every period |
| Rolling horizon, operational run | yes | same chain; each window is charged on its own, on the yearly use that the window alone implies |
| Sizing loop, margin and coupling loops, reliability investment, redundancy, frontier, front, levers, Guided study, solve queue | yes | all through `run_simulation` or `build_lp_chain`; their cost differences have W on both sides |
| Island cost study | yes (new) | its own plain solves; W on the baseline and on every variant |
| Operational gap | no matter | sizes fixed, and it compares PyPSA operating cost only; its text lists wear among the terms left out |
| Island survival | no | sizes fixed; the answer is whether the plan holds, no cost |
| Unit check of process units | no | sizes fixed; the result already says that no added rows are in it |
| Outage sweeps | yes through `run_simulation`, else no | sizes fixed; the answer is unserved energy |

## Every reader of the objective (condition 8)

Status bar and toast, Guided cost, sizing loop cost, levers, frontier, front, island study: contain W, and the cost note names it. Objective breakdown, asset cost check in the assistant and firm-power cost split: W is a line of its own. Finance case, bill, payback: read neither the objective nor bus prices (`test_the_wear_is_never_cash`).

## Conditions, state

1 done. 2 done. 3 done: such a battery is named under its size. 4 done. 5 done: `may_be_too_small`. 6 done in the text and in the note's one-year margin. 7 done: a tangent at the stated life, and a note below 3 years. 8 done. 9 done: a line on the prices page. 10 done: no battery with priced cells, no change of the chain. 11 done, `table/wear.md`.

## GK finance's stand-in, 22 December, on `e12797d4`: charge right, four points

1. Tanks and pumped hydro wore like lithium: one rule now, `bess_roles.cells_wear`, for sizing, finance step and stored-case key (also closes 07).
2. A battery's own running cost on top of the wear: named under its size. It is not changed by the app, see rule C.
3. Named items instead of two suspicions: `table/wear.md`, `tests/test_battery_benefit_bridge.py`.
4. Release note and the over-10 % warning: done.

## Rules from the coordinator (owner reads them 23 December, 02:00Z)

- B. The sizing stays before tax and says so. Open: the line "sized before tax", and naming an asset whose addition lowers the NPV after tax.
- C. A saved project solved again gets the wear, with the old and new size and without blaming the wear for the change (done). Open: the hybrid plant's old 2 EUR/MWh in saved projects. Proposed: name it with one press to remove it, rather than change a saved project unasked.

## GK finance (3), 22 December 23:39Z: GO for the method, five conditions

1. The 2 EUR/MWh of the hybrid plant shown apart: done, end of `table/wear.md`.
2. A saved project keeps its own cost per MWh, and the text under the battery's size names it. Nothing changes the typed value.
3. Whole years in the finance step: named (`table/wear.md`, condition 6 above), not copied into the sizing.
4. W is a line of its own in the yearly cost, and now also in the battery's cost per MWh and net profit: Economics tab, asset panel, cost per carrier, workbook. With it the net profit of a battery at its optimum size is 0 again; without it the page showed a profit no plan earns. Not in the finance case, capex or payback.
5. The curve is read from `services.finance.degradation` itself (`GENERIC_LFP`), never copied. #3168 keeps the replacement by that curve even where a yearly loss is stated, and so does W. What #3168 adds, lower earnings as capacity fades, is in the finance step only: the sizing keeps the full capacity for the whole study and stays optimistic by that amount. Said in one sentence under the battery's size, and to be said in the PR. Finance: a later issue is fine (23 December).

## Owner, 23 December (WEAR-OLD-1, BATTERY-RESOLVE-1)

A saved project's own running cost: named in Issues before a solve, for any battery whose wear the sizing charges (`battery_wear_counted_twice`), with a button that sets it to 0 as one undo step. A battery sized to 0 has no row in Results, so its size before and its running cost stand above the tables.
