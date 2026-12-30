<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 39 Staged plans in the integrated run

Status: PR 1 ready for an agent; conditions and PR split have GK A2's GO (30 December, on 876962521f), its four points are in the text; part of E6-18
Size: L, three PRs
Review: GK A2, GK app (stored record); GK GridSpine for PR 3
Blocked by: PR 1: nothing (#3351 is on master). PR 2 on: #3295, E4-49, E4-38, E4-51. GK A2 reviews from 4 January, 17:00Z. Before 15, which adds the choice of the purchase year

**One run (planning lead, 28 December).** "The integrated run" here is the run users start: #3351, `services/integrated_design/engine.py`. This issue was first written for the sizing in rounds (`/chain-feedback`, `adequacy/sizing_loop_runner.py`), which plans with free sizes and gets no page of its own. Nothing here is built into that loop any more; the table "What stops it" is replaced below.

**Goal:** The integrated run (baseline, upgrade, grid checks) works on a project with several investment periods. It stops five of nine templates today: data centre, microgrid, hydrogen hub, ammonia and concentrator, each staged.

**Not this issue:** which units to add and when to reach the goal. That is issue 15, and it takes its baseline from here.

## What stops it today (#3351 @405e0caa, read, not run)

- `engine.refuse` refuses a network with investment periods, by name, before the start.
- `normal_operation.dispatch` uses the project's own solve, which handles periods, the grid schedule and the project's rates already.
- Not looked at yet, the builder does it first: whether `reliability.fleet_of`, `known_effects.py`, `grid_checks.run` and the records take one period only.

**Already on master from the first version of this issue:** #3332 (24 December), converter and STATCOM rows over several periods. They act in the project's own solve, only on a network that carries their tags, which no template does. The sizing loop still refuses several periods in a plain sentence, so nothing misleads. They stay as they are; PR 1 to 3 below don't build on them.

## Reused

- `services.adequacy.activity.active_mask` for what stands in a period; #3164's rule for the goal in every period.
- `cost_totals.horizon_cost_cells` for the cost by period.
- The campus study per period: #3383 (build years), and issue 43 for the load flow.

## Conditions

1. **One solve over all periods,** as the project's own solve does, never one period after the other. A project set to solve period by period says so in the basis note, as today.
2. **The least-cost plan the baseline is compared with is the project's own solve:** same objective to 1e-6. Sizes may differ at the same cost, so they are compared by fixing them in the other solve.
3. **A cut belongs to a period.** It may only tighten, in its own period. A finding of 2035 never changes what 2027 needs, except through assets that stand in both. A cut on power or energy counts everything that stands in that period as it is then: aged battery, retired units gone. **The solve sizes the battery on the same aged values as the check,** else each round asks for the same cut again.
4. **Every check runs in every period,** on that period's hours, with the assets that stand then and its grid schedule. A battery is taken as it is at the end of the years the period stands for (issue 15, condition 2). The checks run on **all hours** of the period; only the solve may use a reduced year. The run converges only when all periods pass. "Not decided" is no pass: the run ends "not converged" and names period and cause.
   - **A miss that no purchase in the solve can cure** (hospital feeder, repair time of the grid connection, gas supply) ends the run with that cause named and never leads to more units. The staged microgrid is that case after #3295: its one feeder is out 5.83 h/yr at the bad end, goal 3.
5. **One transformer size for the time it stands:** the largest need over all hours of its periods, in MVA, active and reactive power together, both directions. Bought later: counted from its year on; the reliability check of that period then counts two, with their joint failure (1.5 h/yr).
6. The reliability goal holds in each period, never as a mean over them: #3164's rule as it is, both ends per period, the worst period decides. The last plan gets a confirming run with new random numbers, the 5 % shared over all periods and rounds.
7. The off-grid rules are per period already (`solver/island.py`); a test holds that.
8. Cost: the discounted sum on the project's rate, and purchases by year. Two rounds are compared on that sum only, and only on the same hours: a round on reduced hours is first priced on all hours. The result is "a plan that passes", never "the cheapest".
9. The stored record carries figures per period; a record written before stays readable.

10. **Added 24 December, part of PR 1: a baseline that serves the load.** Staged sites with growing load don't serve their last period with today's units. BASELINE-1 (owner) then wants the baseline "as first dimensioned": today's units plus the least-cost ones that serve the load when nothing fails. #3351 leaves `Baseline.dimensioned` empty, and the search starts from none, which stays right for the design. So the record must allow a baseline that is one of the simulated sets: new schema version; result page, report and issue 45 read it.

## PRs

| PR | Content | Size |
|---|---|---|
| 1 | dispatch, costs by period and the baseline that serves the load (condition 10); units **that the search adds** are bought in the first period only; fields of the record for PR 1 and PR 2 | M |
| 2 | reliability per period, record and words | M |
| 3 | grid checks per period | M |

The refusal in `engine.refuse` goes only with PR 3, so nobody gets half an answer.

**GK A2, 30 December:**

1. "First period only" holds for what the search adds, never for the baseline. The baseline is the project's own solve (condition 2), which buys in each period: 3.33, 0.04 and 16.69 MW on the staged data centre.
2. The result says that the added units are all bought in the first period and that buying some later can cost less (issue 15). No "cheapest" beside it.
3. PR 1 and PR 2 end in code that no user can reach. Each has a test that a staged project is still refused by name through the route, and tests that call the new code directly on a staged template.
4. One new record version: PR 1 settles the fields of PR 1 and PR 2, those of PR 2 empty, so that old records need one reader.

## Values that must come out

Solved on 24 December through the app's routes with each project's settings, prices as in #3275. The project's own solve:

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
| Data centre, staged; microgrid, staged | the run ends with an answer in every period, or "not decided" with the true reason |
| Hydrogen, staged; ammonia, staged | with 41 |
| Concentrator, staged | works for the load; concentrate with 41 |
