<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 39 Staged plans in the integrated run

Status: GO WITH CONDITIONS (GK A2, 24 December, worked in); part of E6-18
Size: L, three PRs
Review: GK A2, GK app (stored record); GK GridSpine for PR 2
Blocked by: PR 1: #3059 (or stacked on `claude/batch-1222-52`, which holds it) and E6-18's two PRs, which change the same file. PR 2: nothing. PR 3: PR 1, #3164, #3295 with E4-49, E4-38, E4-51

**Goal:** The integrated run (plan, reliability check, dispatch check, plan again) works on a project with several investment periods. It stops five of nine templates today: data centre, microgrid, hydrogen hub, ammonia and concentrator, each staged.

**Not this issue:** which units to add and when to reach the goal. That is issue 15, and it takes its baseline from here.

## What stops it today (master 616a088a, read, not run)

| Place, under `pypsa-gui/backend/services/` | What it does |
|---|---|
| `adequacy/sizing_loop_runner.py:485` `reduce_year` | refuses a network with periods |
| the same, line 797 | calls `n.optimize` without `multi_investment_periods`, so it would not size by period |
| `solver/pcs_statcom.py:256` `_add_rows` | refuses more than one period |
| `solver/envelope_floors.py` | run hours per period already; power and energy floors once for the whole horizon |
| `adequacy/sizing_loop.py:79` `CUT_DIRECTIONS` | one value per limit (import cap, flicker, battery floors), not one per period |
| `study_chain/feedback_template.py` `ram` | one reliability diagram for the whole project |

## Reused

- `time_aggregation_service.aggregate_period_snapshots(n, period, cfg)`: made for one period of several. The loop feeds it a view with period 0 today.
- `_prepare`: already passes the project's rates (`rates_in_force`), the grid schedule by period (`apply_energization`) and `multi_period` to the commercial layer.
- `stress_bundle.bundles_by_period`, `study_chain/bundle.py` (`BY_PERIOD`): the shape "one member per period".
- PyPSA's `get_active_assets(period)` for what stands in a period.
- `cost_totals.horizon_cost_cells` for the cost by period.

## Conditions

1. **One solve over all periods,** as the project's own solve does, never one period after the other. A project set to solve period by period says so in the basis note, as today.
2. **Without a cut, round 1 at full hours is the project's own solve:** same objective to 1e-6. Sizes may differ at the same cost, so they are compared by fixing them in the other solve.
3. **A cut belongs to a period.** It may only tighten, in its own period. A finding of 2035 never changes what 2027 needs, except through assets that stand in both. A cut on power or energy counts everything that stands in that period as it is then: aged battery, retired units gone. **The solve sizes the battery on the same aged values as the check,** else each round asks for the same cut again.
4. **Every check runs in every period,** on that period's hours, with the assets that stand then and its grid schedule. A battery is taken as it is at the end of the years the period stands for (issue 15, condition 2). The checks run on **all hours** of the period; only the solve may use a reduced year. The run converges only when all periods pass. "Not decided" is no pass: the run ends "not converged" and names period and cause.
   - **A miss that no purchase in the solve can cure** (hospital feeder, repair time of the grid connection, gas supply) ends the run with that cause named and never leads to more units. The staged microgrid is that case after #3295: its one feeder is out 5.83 h/yr at the bad end, goal 3.
5. **One transformer size for the time it stands:** the largest need over all hours of its periods, in MVA, active and reactive power together, both directions. Bought later: counted from its year on; the reliability check of that period then counts two, with their joint failure (1.5 h/yr).
6. The reliability goal holds in each period, never as a mean over them: #3164's rule as it is, both ends per period, the worst period decides. The last plan gets a confirming run with new random numbers, the 5 % shared over all periods and rounds.
7. The off-grid rules are per period already (`solver/island.py`); a test holds that.
8. Cost: the discounted sum on the project's rate, and purchases by year. Two rounds are compared on that sum only, and only on the same hours: a round on reduced hours is first priced on all hours. The result is "a plan that passes", never "the cheapest".
9. The stored record carries figures per period; a record written before stays readable.

10. **Added 24 December, needed before PR 3: a baseline that serves the load.** Staged sites with growing load don't serve their last period with today's units. BASELINE-1 (owner) then wants the baseline "as first dimensioned": today's units plus the least-cost ones that serve the load when nothing fails. #3351 leaves `Baseline.dimensioned` empty, and the search starts from none, which stays right for the design. So the record must allow a baseline that is one of the simulated sets: new schema version; result page, report and issue 45 read it.

## PRs

| PR | Content | Size |
|---|---|---|
| 1 | reduction, solve and cuts per period; transformer, flicker, battery and dispatch checks per period | M to L |
| 2 | the PCS and STATCOM rows for several periods, the grid checks that read them | M |
| 3 | reliability check per period, record and words | M |

## Values that must come out

Solved on 24 December through the app's routes with each project's settings, prices as in #3275. Round 1 at full hours, no cuts:

| Template | Objective, EUR million, discounted | New units |
|---|---|---|
| Data centre, staged | 470.38 | engines 3.33 / 0.04 / 16.69 MW; battery 0 / 0.71 / 0.36 MW |
| Microgrid, staged | 33.95 | solar 10 / 10 / 10 MW; battery 6.39 / 6.39 / 2.65 MW; no diesel |

- By hand, data centre 2027: the off-grid rule needs 41.67 MVA x 0.8 + 10 = 43.33 MW, so 3.33 beside the 40.
- One period alone gives the same figures as the one-period template with the same data. Mutant: a cut of 2035 applied in 2027.
- A made-up site with two periods, solved by hand: the import cap binds only in the second one.
- Time of each staged template is measured and stated; the concentrator has 3,090 steps.

## Templates (ALL-TEMPLATES-1)

| Template | Expected here |
|---|---|
| Data centre; microgrid; hydrogen; hybrid plant | does not apply: one period; unchanged to the last digit |
| Data centre, staged; microgrid, staged | the run ends converged, or not converged with the true reason |
| Hydrogen, staged; ammonia, staged | with 40 |
| Concentrator, staged | works for the load; concentrate with 41 |
