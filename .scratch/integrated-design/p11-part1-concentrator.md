<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 16 (P11), part 1: plan for the concentrator

Status: ready-for-agent, once #3500 is in master and GK A2 has agreed to the rule under "The change".

For a builder who has not worked on issue 16. Contract: `issues/16-p11-products.md` on `claude/reliability-network-spec`. Plan of part 1: `p11-part1-plan.md` beside this file. State of all slices: `p11-part1-state.md`. **Measured** = run on 29 December 2026 on #3500 @b439c853e9.

## In short

1. **The simulation already reads and runs the concentrator:** crusher, mills and flotation in a row, with a contract that pauses between shipments. No new module is needed.
2. **One fault makes its figures wrong.** With the ore stockpile and the concentrate shed both below full, the hourly plan doesn't care which of the two fills. It throttles the mills while there is ore, and a later shipment is short.
3. **The cure is one rule:** the store nearest to the delivery fills first. A trial patch is ready (`repro/concentrator/nearest-store.patch`, 99 lines).
4. **To solve as well:** some hard years end without a decision on when the units run.

## What is there

All in `pypsa-gui/backend/services/adequacy/`:

| File | Does |
|---|---|
| `product_system.py` | `read_system`: one period of a solved network as arrays |
| `product_dispatch.py` | `Dispatch.run`: a 48 h plan every 24 h and at every outage change; stores, late deliveries |
| `product_units.py` | units that are off or above a minimum load |
| `product_range.py` | the range of the delivered share |
| `product_reliability.py` | `product_reliability`: draws the outages, gives the result |

Tests: `pypsa-gui/backend/tests/test_product_*.py`. The rules of the plan are in the module text of `product_dispatch.py`; read that first.

The template `eh_concentrator_staged`, period 2027:

- mine → crusher → `ore_fine` with a stockpile of 19,200 t → two mills (each 60 to 100 % load, 12 h minimum running time, 4 h to restart) → `slurry`, no store → flotation (50 to 100 % load) → `concentrate` with a shed of 40,000 t
- shipments of 324 t/h for 48 h, once in 1,030 modelled hours; the modelled hours repeat 8.5 times a year
- failure data for the grid connection only; everything else never fails and is named

## The fault

`Dispatch.cost` gives every full store the same worth (`_KEEP`), so moving ore on to the shed gains nothing. It also puts a price on every draw from a product store (`_DRAW`), and `_in_steps` holds those draws at what the losses ask for. The stockpile therefore never helps to refill the shed.

Six years, crusher, mills and flotation each out 7 % of the time (repairs of 48 h), stores full at the start. Delivered in time / with late delivery (Measured):

| Seed | Today, 48 h window | Today, 96 h | With the rule, 48 h | With the rule, 96 h |
|---|---|---|---|---|
| 1 | 65.4 / 99.5 % | 69.3 / 100 % | 100 / 100 % | 100 / 100 % |
| 2 | 49.4 / 97.2 % | 53.9 / 97.6 % | 100 / 100 % | 100 / 100 % |
| 3 | 67.5 / 98.4 % | not decided | 100 / 100 % | 100 / 100 % |
| 4 | 70.7 / 100 % | 74.1 / 100 % | 100 / 100 % | 100 / 100 % |
| 5 | 57.5 / 97.0 % | not decided | 97.0 / 100 % | 96.6 / 100 % |
| 6 | 17.7 / 80.8 % | not decided | 30.6 / 91.5 % | not decided |

The 7 % is an assumption for the test, not data of the template.

Ammonia has two stores in a row too (`h2_storage`, `nh3_tank`). There the rule changes little: 12 years of 2035 give 98.099 % in time today and 98.089 % with it; with late delivery 99.594 % and 99.591 %. Single years move by up to 0.05 points, both ways (Measured). The hydrogen hub has one product store, so the rule can't touch it.

**The figures also depend on the version of the solver.** Two versions fill the two stores in a different order, and today's plan allows both. The ammonia template, 2035, two draws of two years each (Measured):

| | HiGHS 1.14.0 | HiGHS 1.16.1 |
|---|---|---|
| Missed in time, today | 34,581 MWh | 34,433 MWh |
| Missed in time, with the rule | 34,562 MWh | 34,562 MWh |

Today 886 plans start from the same state in both versions, and all of them have the same losses, trips and running hours; the states drift apart because of the stores. With the rule all 1,163 plans agree.

## The change

**A store's content moves on to a later store** when that later store

- is reached from it through links, and not the other way round,
- serves exactly the same loads, and
- loses no more of its content over time.

Then nothing speaks for holding the content back: what is further on can be delivered with fewer machines running. Batteries are left out, as electricity serves other things too.

In `product_dispatch.py`:

- `_steps_to_the_last(system)`: for each store, how many later stores its content can still move on to
- `cost`: a full store is worth `_NEARER` (10 %) more for every store it comes after
- `Dispatch.reserves`: the product stores with no later one. Only their draws carry `_DRAW` and are held at what the losses ask for. The row `_Model.drawn` and `_in_steps` have to use this same list; with two different lists the ammonia plan has no solution (I made that mistake).

**This changes a rule that GK A2 approved:** "product stores give no more than the losses ask for". For a store with a later one, its content may now also become a late delivery. Ask GK A2 first, with the two tables above. My recommendation: agree, as the plant does the same thing either way (it runs the machines after the stockpile harder), and late deliveries already go before full stores.

## Hand case

`repro/concentrator/hand.py`. Mine 100 t/h, stockpile 500 t, mill 150 t/h, shed 2,000 t. Shipments of 200 t/h in the hours 0 to 9 and 40 to 49. Both stores start full. The mill is out from hour 12 to 59.

- Hours 0 to 9: the mill runs at 150 t/h, 100 from the mine and 50 from the stockpile. The shed ends at 2,000 + 1,500 − 2,000 = 1,500 t, the stockpile at 0 t.
- Hours 10 and 11: 100 t/h. The shed holds 1,700 t when the mill fails.
- The second shipment asks for 2,000 t: **300 t are missed**, and made up once the mill is back.

With the patch the simulation gives 300 t. Today it gives 550 t with HiGHS 1.14.0 (Measured).

## Tests to write

Each with a mutant that fails it.

| Test | Mutant |
|---|---|
| The hand case, 300 t | `_NEARER` = 0; `_DRAW` on the stockpile |
| The same case with 48, 96 and 168 h windows: the same amounts | as above |
| A store that also serves a second contract doesn't move on | "the same loads" left out |
| A later store that leaks more doesn't take over | "loses no more" left out |
| Two stores that lead to each other: neither moves on | the condition on the direction left out |
| Three stores in a row fill from the last one back | steps counted as 0 or 1 |
| A battery is worth the same as before | batteries counted |
| Late deliveries with a stockpile and a shed: a plan is found, and the shed gives none | `drawn` with all stores |
| The template: 2027 is read, with its units, stores, shipments and notes | – |

## Open points

1. **"Not decided".** The solver stops after `MOST_NODES` (20,000) branches when it can't settle when three units run. One such plan leaves the whole period without a figure, and a study has hundreds of years. In the trials it hit one year with today's rule and a 48 h window (seed 6, each link out 12 % of the time), and none of the ten with the new rule and 48 h. That is too few to rely on. First count it over 100 years or more. If it happens, ways to try: a limit on the order of two equal mills (they are the same machine twice, so the solver tries every plan twice), more branches, a looser `_GAP_LOSS`. Each needs a proof that the figures stay the same. Never drop the year: hard years are the ones with losses.
2. **Run time.** 117 to 174 s for one draw at 7 % (two years and 720 h), twice as long as today's rule; four at a time on 4 cores. 400 years would take about 4 hours per end of the failure values, without the worst states of `product_range`. The owner allows 24 h for a chain (RUNTIME-24H-1). Two equal mills in a fixed order should help here too.
3. **Shipments.** The template repeats 1,030 modelled hours, so every shipment comes after the same gap. Real ships come irregularly. Check that a repeated window that begins or ends inside a shipment counts it once, and say in the result that the schedule is the modelled one.
4. **Late delivery of a shipment.** A missed shipment comes in hour by hour, as it is produced. In reality it needs a ship. Ask GK A2 whether a note is enough. The make-up period stays 720 h unless the delivery terms say otherwise.
5. **Buying in.** The template has no supplier, so `bought_in` is None. Nothing to do.
6. **Wish of GK A2 for the first PR that shows a product result** (part 2, not this slice): tell the user that a unit is kept running wherever it can be, even where a stop would lose less.

## Order of work

1. Send GK A2 the rule with the tables; wait for the answer.
2. Branch from master once #3500 is in. `git apply --check .scratch/integrated-design/repro/concentrator/nearest-store.patch`, then write the tests before you apply it.
3. Count open point 1, and solve it if needed.
4. Run again: 12 ammonia years, the hub (its figures must not move: 99.299 % in time, 40 years, seed 1), and the concentrator for 40 years.
5. `scripts/coord/prepush.sh` against master, then the tests that scan the code, with nothing else running. Two of them have a limit of 10 s.
6. One PR, base master, well under 1,500 lines. Reviews: GK A2, then second pass. No screen text, so no UX review.

## How to run the trials

The solved template isn't in the repository. From `pypsa-gui/backend`, with `PYTHONPATH=.:../..`:

```python
import project_templates.eh_templates as T, tests._year_base as Y
n = Y.build_for_solve(T, "eh_concentrator_staged")
n.optimize(solver_name="highs", multi_investment_periods=True, solver_options={"mip_rel_gap": 0.01, "threads": 1})
n.export_to_netcdf("concentrator.nc")
```

Then `python <repro>/concentrator/hand.py`, and `python <repro>/concentrator/years.py concentrator.nc 1 0.07 48 96` for seed 1, 7 % and both windows.

## Rules that hold

- Nothing in the code names a template (GENERIC-1).
- Leave the sampling, coupling and storage code of `mc.py` alone.
- Accuracy before speed (ACCURACY-FIRST-1).
- A release note is a new file under `doc/release-notes.d/`.
