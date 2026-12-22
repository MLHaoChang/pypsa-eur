<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8: the loops

Every number here was recomputed outside the loop it checks. Findings: `issues/e8-*.md`.

## Not checked: the next check starts here

- That a value typed by the user reaches every round unchanged.
- A hub solve stopped by the time limit inside the frequency-cuts loop.
- Whether 268.2 MW in E8-39 is the cheapest design; no brute force over battery and schedule together.
- Frequency cuts and tuning where both change something; no such site was found.
- Campus purchase, islanded flow and tuning at 100 kW.
- The debt, IRR, PPA and voltage-collapse stops on a case that does not settle: read only, except the debt loop (1,500 random loans).
- The parts of the chain feedback loop that are still being built.

## 1. Sizing loop

| Item | What the code does |
|---|---|
| Start | Design-intent comparison (`routers/compare.py`), chain feedback (`study_chain/feedback_template.py`) |
| Each round | Solves a fresh copy of the project under all cuts so far; reads the forward checks of that solve; tightens cuts |
| Changes | Cuts table (import cap, Pst, PQ margin, smoothing, grid-forming MVA, battery floors); transformer frozen after round 2 |
| Stop | All checks pass; cost moved < 0.5 % and sizes < 2 % with a check failing (not converged); no tighter cut (not converged); no lever (unresolved) |
| Limit | 5 rounds, then one full-year solve when the rounds used a reduced year |
| State | In memory; nothing is written to the project |
| Ends shown | converged, not converged, unresolved, failed, aborted |

Checked:

- **Last round used.** Each round starts from `base.copy()` with the merged cuts; the pq margin grows by the measured shortfall only, floors are absolute, so nothing is added twice.
- **The end is the truth.** Sizes, checks and verdict come from the final solve. The cost does not: E8-01, E8-02, E8-03.
- **Right answer.** Brute force over four transformer sizes at two transformer costs: E8-05.
- **Stops.** Controller read end to end; only an empty failing list on an optimal solve gives "converged".

## 2. Margin loop and Monte Carlo loop

| Item | Margin loop | Monte Carlo study |
|---|---|---|
| Start | `POST /results/margin_loop` | `POST /results/mc` |
| Each round | One capacity expansion at a reserve margin, then a sampled LOLE of that plan | A batch of draws |
| Stop | Target met, then bisection between miss and met; ceiling missed; budget | Coefficient of variation of LOLE at or below 5 %, or the draw limit |
| Limit | 8 solves plus one probe | `MAX_DRAWS` |
| State | A private copy; the project changes only with "apply final", withheld after an edit | One snapshot; writes nothing to the network |
| Ends shown | met, not confident, budget exhausted, unreachable, aborted, failed | done, aborted, failed; the result carries `converged` |

Checked:

- **Right answer.** Against a sweep of 11 margins and an exact enumeration of unit states: E8-08, E8-09.
- **Sampling.** LOLE within 0.3 h of exact at 4.3 h and within 0.01 h at 0.16 h and below, 2000 draws. Two seeds give the same margin.
- **Stops.** Target 0.0008 h, too fine for the draws: "not confident", as it should. Ceiling missed: named.
- **ELCC bisection.** Right for large units (24 random fleets against exact enumeration, worst 3.3 % of the nameplate); full credit for any unit of 0.5 MW or less: **E8-36**. By reading: every probe reuses the baseline's draws, a stop mid-way returns "aborted" with no credit.

## 3. Coupling, frontier and front

| Item | Coupling loop | Frontier study | Front study |
|---|---|---|---|
| Each round | Expansion under an energy cap, then sampled LOLE | Expansion per cap | Expansion per reliability level and CO2 limit, then sampled LOLE |
| Stop | As the margin loop | All caps done | All points done |
| Limit | 8 solves | The list of caps | 16 solves |
| State | A private copy | A private copy | A fresh copy per point |
| Ends shown | met, not confident, budget exhausted, unreachable, aborted, failed | done, aborted, failed | done, aborted, failed |

Checked:

- **Right answer.** Coupling loop against a sweep of caps and exact enumeration: finds 60.8 per 10,000 where the sweep has its step between 60 and 70. Faults: E8-06, E8-07.
- **Nothing carried over.** The coupling loop reuses one copy for all rounds; its cost at a cap of 50 equals the cost on a fresh copy (1,424,217.5 EUR).
- **Front.** Six points against a merit-order dispatch and cost sum written by hand: total cost and CO2 agree to the euro and the tonne; the CO2 limit holds; the front marking is right.
- **Stops.** E8-10. The front reads the condition and is right.

## Hand-off, 2026-12-22

Loops 1 to 3 are checked. Still open, in this order:

4. **Campus loops.** Frequency cuts: run, see below.

   | Item | Frequency cuts (`apply_loop`) |
   |---|---|
   | Each round | Merges the proposed cuts into `island_cuts.json`, re-solves the hub, refreshes the campus ratings, reruns the campus study, reads the next proposals |
   | Stop | No proposals ("all pass"); no new cut; stop request; 3 trials ("N reached") |
   | State | `island_cuts.json` and the campus file; each trial is written before its solve as "not finished" |

   Checked on a hub with two hours (`harness/e8_freq_cuts.py`):

   - **Stops for the right reason:** no. "All pass" is read from an empty list of cuts: E8-18.
   - **Refusals.** A pickup block too large for the gensets, and too little genset inertia, are refused by the solve with the cause named. The trial then stays in the history as "not finished", with its cuts on disk.
   - **Every round uses the last round.** The re-solved battery (10 to 23.2 MW) reaches the campus file and the next check, in MW, MVA and MWh.
   - **Second route** for the genset start: `harness/e8_exact_e4.py`; E8-19.

   Still to test: a cut is dropped when an equal or tighter one is already applied, so an hour that still fails under its own cut ends as "no cut can fix what still fails"; the last trial's cuts stay on disk when the loop ends "N reached"; least cost against brute force.

   The session building GridSpine 02 and 03 changes this loop (`claude/gridspine-coherence-02-03-campus-follows-solve`): the refresh of ratings moves into the run, typed ratings stay and are named. The stop rule is unchanged there.

   | Item | Island tuning |
   |---|---|
   | Start | "Recommend GFM settings", on the last campus run |
   | Each round | One droop and one inertia for all grid-forming converters, run through the E1, E2, E3 and E5 events |
   | Stop | Highest droop, then lowest inertia that passes, 8 halvings each; then a check on a finer time step |
   | Limit | 1500 simulations; then "incomplete", never a capacity verdict |
   | State | `campus_gfm_settings.json`; the project changes only with "apply" |
   | Ends shown | unchanged, recommended, not achievable, incomplete |

   - **Right answer.** `harness/e8_gfm_tuning.py` compares the search with a grid of 48 settings on random islands (one genset, one battery, islanding and a load step): 48 islands, then 330 more (186 recommended, 106 "not achievable", 38 unchanged): no disagreement.
   - **Stops.** No case at all reads as a pass: E8-20.
   - Not covered: several converters with different settings, a rise of the current limit, a real multi-hour run.

   **Electrical assets.** `campus_milp.py` is the joint choice of the electrical assets, not unit scheduling as I wrote before; I found no loop in `gridspine/static/campus_*.py` that schedules units.

   | | Least-cost loop (`campus_invest.py`) | Joint optimisation (`campus_milp.py`) | Reactive dispatch (`campus_reactive.py`) | Taps (`campus_taps.py`) | Voltage control (`voltage_control.py`) |
   |---|---|---|---|---|---|
   | Each round | One need moves to its next candidate, then a full AC check | Linear model around the AC point, solved, then a full AC check | Sources, then capacitor steps, onto the band edge | Dispatch, then taps with it held | One command to all units |
   | Stop | No failure, or one need has no candidate left | Point stays, cost moves less than the tolerance, or the step falls below its floor | Within 0.01 Mvar | Taps stay | Root found |
   | Limit | 25, named in the reason | 20, "stopped at the iteration cap" | 30, no message; the band check afterwards still judges the result | 3 rounds, then flagged | none needed |
   | Start | Cheapest of each need | The least-cost result | Nothing dispatched | The file's taps | Both ends first |
   | On no result | Need "unresolved" | Least-cost result, with its reason | Nearest to the band | Smallest excursion | "not converged" or at its limit |

   - **Joint optimisation: right answer.** `harness/e8_campus_joint.py` against every combination solved directly: 138 random campuses, 123 the same cost, 13 where neither finds a design. In 2 the cheapest design passes by less than 0.01 Mvar and the engine takes the next one, in one case 19 % dearer (not a fault).
   - **Least-cost loop:** E8-23 (not the least cost), E8-22 (stops with other needs open), E8-24 (the comparison).
   - **Reactive dispatch:** E8-21, 4 of 120 random hours. It never passes an hour that fails.
   - **Taps and voltage control:** read, not run again. The suite already compares the taps with every position, for one and two groups, and tests the control loop on both grids and at its limits.
   - **Shipped templates** (each solved as the app does it, then drafted and bought both ways): see the table at the end. E8-27.
   - Not covered: several hours at once in the brute force, cables and switchgear in the brute force, a job cancelled while it runs (there is a test for it in the suite).
5. Chain feedback (`study_chain/feedback.py` with `feedback_template.py`; the queue job is in open PR #3059):

   | | |
   |---|---|
   | Each round | Planning (the sizing loop), then the reliability check, then the dispatch check |
   | Moves between rounds | Sizing cuts, the firm floor, a derate per generator; each only tightens, with its source |
   | Stop | Planning converged, both checks ran, judged something, passed, and nothing tightened |
   | Limit | 4 rounds (8 at most) and an optional time budget; ends "not converged" and names what still moved |
   | Ends shown | converged, not converged, failed, stopped, interrupted, budget ended, inputs changed or not checked |

   - **Right answer:** E8-25, the reliability check judges the saved grid size.
   - **Cost:** reads the sizing loop's `cost_eur`, so E8-01 reaches the comparison between rounds.
   - **Stops:** read in the code and in its tests; every end has its own word and none reads as a pass. A derate has no tolerance, so rounding noise could keep the loop moving; it would then end "not converged", never "converged".
   - Not covered: a run through the queue (#3059), the staged template.
6. Numerical iterations and debt:

   | Loop | Stop and limit | On no result | Checked |
   |---|---|---|---|
   | Islanded load flow (`island_flow.py`) | Every unit within 0.00001 MW of its law; 60 rounds | "not viable", with the reason | **E8-26**; `harness/e8_island_qv.py` |
   | Collapse point (`voltage_stability.py`) | Interval below its tolerance; stops at 10 x the planned load | Shown as a lower bound | Read. The suite compares it with the formula for two buses |
   | Contingencies, line outage factors, steady load flow | No loop of their own; one solve per case | Case listed as not solved | Read |
   | Debt on total uses (`finance/debt.py`) | Loan and draw timing within one millionth; 50 rounds | "not established", with the remainder | `harness/e8_debt_identities.py`: 1,500 random loans, 1,365 established, no miss |
   | Sculpted debt | Formula, no loop | "not established" when it exceeds the uses | As above: the cover ratio is the target every year |
   | Price for a target return (`finance/engine.py`) | Root to 1e-12, then the return is computed again at that price | "no root" or "ambiguous", with the candidate price | Read |
   | Rate of return (`finance/metrics.py`) | Scan from -99 % to 1000 %, each crossing refined | "not established"; several sign changes are flagged | Read |

7. Loops after each other on one project:

   | Order | Result |
   |---|---|
   | Solve, trade-off study, apply a design, reliability, solve, reliability | **E8-28** (0.20 h shown, 0.39 h right), **E8-30** (a design with an unbuilt asset blocks the solve). `harness/e8_front_apply.py` |
   | Solve, edit several assets, reliability | **E8-28** |
   | Sizing loop, chain feedback, reliability | **E8-25** |
   | Margin loop, keep its plan, read the cost | **E8-31** |
   | Margin loop six times, each kept | **E8-32**: 26,280 to 340,959 EUR with the target met from the start |
   | Unserved-energy loop six times, each kept | Same setting and cost each time |
   | Frequency cuts, load changed, solve, campus run, cuts again | **E8-35**: battery 382.9 MW, 262.5 MW from a fresh start |
   | Frequency cuts, tuning, cuts | tuning answers "capacity is needed" at 10, 60, 150 and 260 MW, so nothing changes. An order where both act was not found |
   | Frequency cuts, taken back, solve, cuts again | **E8-39**: 327.4 MW instead of 382.9 MW |
   | Control strategy, solve, campus run, again | settles after one round at 60 MVA (weak grid), nothing to change at 300 and 2,000 MVA. Both starts, grid-following and grid-forming, end the same at 60 MVA. One grid transformer: **E8-41** |
   | Campus purchase, purchase again | the same purchase, 182,368 EUR per year |
   | Campus run stopped before its purchases | **E8-40**: old settings beside the new sizing |
   | Frequency cuts that cannot be met, then a plain solve | **E8-34**: the project stays infeasible |
   | Margin then unserved-energy loop, and the other way round, each kept | Same plan both ways. The second loop leaves the first one's setting in force. The margin loop says so, the unserved-energy loop does not |

Not covered in loops 1 to 3:

- the sizing loop on a real reduced year (my case is one day long, so its rounds and its full-year solve cover the same hours), its `import_cap` cut, and unit commitment;
- stop, server restart and a second user, for every loop: read in part, not run;
- "apply final" of the coupling and margin loops, and applying a front point: read, not run;
- more than one investment period, storage, and the energy-hub study's own use of these loops;
- the small test per loop that the brief asks for in the suite. The harness cases stay in `harness/` because most of them show an open fault.

Harness: `harness/e8_adequacy_loops.py` (cases c1, c2, m1, m2, t1, t2, f1) and `harness/e8_exact_lole.py`. The sizing-loop figures of E8-01 to E8-05 come from the network in `tests/test_sizing_loop_runner.py`; the scripts are `harness/e8_sizing_*.py`.

### Asked by the coordinator after loops 1 to 3 were checked

- **Inputs of each loop**: done from the code, see "Inputs of each loop" at the end. Not checked: that a typed value survives every round.
- **The E8-01 pattern** in the margin, Monte Carlo, coupling and frontier loops: a size fixed by switching extendable off, and with it its cost, budget share or outage data. `sweep.freeze_capacities` keeps the size extendable, so the cost stays (read). Applying a trade-off design switches it off: E8-30, and the old size stays: E8-28.
- **ELCC**: done, E8-36.
- **Small network**: done, see "A 100 kW site" at the end.
- **Campus loops**: infeasible in the middle of the cuts loop: E8-34. Campus run stopped: E8-40. Joint optimisation cancelled: keeps its best point and says "cancelled" (read). Not run: a hub solve stopped by the time limit inside the cuts loop.
- **Re-run the cases on the builders' heads** when they ask: "Sizing loop fixes" (E8-01 to E8-04) and "Reliability search loops" (E8-06 to E8-10 without E8-05).

## Asked by the coordinator: old solved sizes in the chain

Question: which hand-offs fall back to the last saved solve when this plan has no value? Every place that makes an asset fixed, and every reader of the solved size, was searched.

| Place | Result |
|---|---|
| Chain feedback, reliability check | **E8-25** |
| Bulk edit, then any reliability run | **E8-28** |
| Mix scenario, reliability stage before planning | **E8-29** |
| Applying a trade-off point | **E8-28**, shown on the optimistic side |
| Edit of one asset | Clean: the solved size is cleared |
| Campus draft | Clean: a fixed asset has its own size |
| Islanded survival check | Clean: refuses an asset without a solved size |
| Grid strength (short-circuit ratio) | Clean: a fixed asset has its own size |
| Investment baseline, tornado, sizing loop | Fix the size and then solve again, which rewrites it; read, not run |
| Backup fleet cost (`dc_backup.fleet_mw`) | Reads the solved size of fixed units too, so E8-28 reaches it; read, not run |

## Asked by the coordinator: the shipped templates

Each template solved through the app, drafted, then bought with the default library, 20 % margin and N-1 (`harness/e8_templates.py`). EUR per year.

| Template | Least cost | Joint optimisation | Bank |
|---|---|---|---|
| eh_datacenter | 612,071 | same | none |
| eh_datacenter_staged | 649,992 | same | none |
| eh_h2_hub | 603,097 | same | none |
| eh_h2_hub_staged | 726,806 | same | none |
| eh_ammonia_staged | 603,097 | same | none |
| eh_microgrid | 55,950 | same | none |
| eh_microgrid_staged | 74,087 | same | none |
| eh_ipp_hybrid | 247,417, grid cable not met | error (E8-27) | none |
| the same on #3120 | 185,563 | same | none |
| eh_concentrator_staged, first period | 117,750, grid transformer not met | error (E8-27) | none |
| the same on #3127 | 235,752 | same | none |

A stricter power factor at the grid connection (loads as drafted, 0.98). The hybrid and the concentrator were not run:

| Limit | What changes | Cost of the 20 % margin on the bank |
|---|---|---|
| 0.98 | eh_datacenter_staged: 10 Mvar bank, 665,739 | 2,672 (5 Mvar without the margin) |
| 0.99 | eh_datacenter: 5 Mvar bank, 625,147; staged: 10 Mvar, 665,739 | none, the next size is the same |

The power factor of the loads (least cost only):

| Template | Grid limit | IT 0.98, others 0.95 | All 0.95 |
|---|---|---|---|
| eh_datacenter | grid code | 612,071, no bank | 612,071, no bank |
| eh_datacenter | 0.98 | 612,071, no bank | 627,818, 10 Mvar |
| eh_datacenter_staged | grid code | 649,992, no bank | 649,992, no bank |
| eh_datacenter_staged | 0.98 | 665,739, 10 Mvar | 671,082, 20 Mvar |

eh_microgrid, eh_microgrid_staged, eh_h2_hub and eh_ammonia_staged have no IT load. With all loads at 0.95 they buy the same as today, at both limits.

## Inputs of each loop

Read from the code. "Fixed" means a constant that the user can neither see as a setting nor change.

| Loop | User sets | Fixed in the code | Remark |
|---|---|---|---|
| Sizing loop | link, swing, ramp, X/R, limits, transformer list | 5 rounds, sizes held after round 2, cost within 0.5 %, capacity within 2 % | **E8-33** |
| Chain feedback | rounds 1 to 8 (4), the availability target | cost drop of one millionth | E8-25 |
| Unserved-energy loop | target hours, draws, seed, start, solves up to 8 | lowest cap 0.01 per 10,000 and 1 MWh | 1 MWh stops small networks: E8-07 |
| Margin loop | target hours, draws, seed, solves up to 8 | start 5 % above the plan's margin, margin up to 500 % | E8-09, E8-32 |
| Monte Carlo | draws (the goal's value), seed, spread | at most 2,000 draws | the page states the stopping rule |
| Trade-off study | levels, CO2 caps, lever, draws (500) | 16 solves, seed 0, spread 5 %, base margin 10 % | |
| Frequency cuts | limits and scenarios in the island settings | 3 trials | the page states the trials |
| Grid-forming tuning | whether the current limit may rise | 1,500 simulations, 8 halvings | |
| Islanded load flow | none | 60 rounds, 0.00001 MW | E8-26 |
| Least-cost purchase | margin, N-1, grid code, library | 25 rounds, 3 units per type | 3 units is named in the reason |
| Joint optimisation | as above | 20 rounds, 1 EUR, 8-sided limit for apparent power | |
| Tap positions | who controls the tap at the connection | 3 rounds | flagged when not settled |
| Voltage collapse | none | step 20 %, 0.1 MW, 5 outages | |
| Debt | tranches, rates, target cover | 50 rounds, one millionth | |

## A 100 kW site

The same site at full size and at a thousandth (the cuts loop: a hundredth, 200 kW). Sizes and costs must scale, hours and verdicts must stay.

| Loop or study | Result |
|---|---|
| Margin loop | same |
| Unserved-energy loop, target met at the first cap | same |
| Unserved-energy loop, first cap missed | **E8-07**: gives up after one solve |
| Monte Carlo | same, 0.161 h |
| Analytical hours | **E8-37** (E4-01): 20.06 h, 0.158 h at full size |
| Firm credit | **E8-36**: 100 %, exact 69.5 % |
| Trade-off study and frontier study, 4 points each | same |
| Frequency cuts, 200 kW | same cuts, battery 383.5 for 382.9 MW |
| Voltage collapse, connection capacity | **E8-38** |
| Campus purchase, islanded flow, tuning | not run at 100 kW |

Fixed limits searched for by name and by pattern in the services and in `gridspine/`. Those left are small even at 100 kW (0.01 kW or less), or are these:

- Unserved load counts from 1 kW, 1 % of a 100 kW load. The plausibility panel reports the limit.
- The solver log calls storage "uneconomic" when no unit exceeds 10 kW.
- The report prints "none built" below 5 kW.
- Several result pages print MW with one decimal, so 40 kW reads 0.0. Seen in the code, not counted page by page.
