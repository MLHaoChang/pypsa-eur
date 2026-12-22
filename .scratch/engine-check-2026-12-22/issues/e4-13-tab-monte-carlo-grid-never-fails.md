<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-13 — The Monte Carlo run on the Reliability tab takes the grid's own units as never failing

Status: in review
Rank: A
Area: E4, Monte Carlo

**What is wrong.** Behind a marked grid link, the run samples the site's units and the link, but not the units on the grid side. The energy hub study samples both sides, and so does the screening since E7-02. The tab's run therefore reads too few hours of shortfall.

**Reproduction.** `.scratch/engine-check-2026-12-22/repro/e7/grid_side.py`. Site: engines of 20, 15 and 10 MW, load 6 to 44 MW, a 12 MW link. Grid: units of 30 and 25 MW (outage rates 4 % and 10 %), 35 MW of load. 120 h.

| | Hours short | MWh not served |
|---|---|---|
| Full enumeration | 4.24 | 27.5 |
| COPT screening | 4.24 | 27.5 |
| **The tab's Monte Carlo**, 20,000 draws | **3.25** (3.10 to 3.39) | **16.9** (15.8 to 18.1) |

**Cause.** `mc_loop_runner.start_mc` builds its fleet with `link_supply.assemble_fleet`, which has no grid side. The study adds the second area in `eh_stages.scope_fleet`.

**Fix.** The run reads both sides through `eh_stages.scope_fleet`, so that the tab, the study and the screening count the same units. Check the loops that share `assemble_fleet`.

## The same run calls a goal met without the feeders of loads that must stay on

Rank A: a false pass. Run on master `5e64adbe`, `repro/e13/test_goal_met_without_the_feeder.py`, goal 1 h/yr, seed 1:

| Plan | The tab's run | Its verdict | Left out: site transformer | Hub study |
|---|---|---|---|---|
| Data centre | 0.50 h (0 to 1.21), 2,000 draws | **pass**: "at or under the 1 h/yr goal" | 43.8 h/yr | 44.45 h/yr |
| Data centre, staged (18 years) | 0 h (0 to 0), 500 draws | **pass** | at most 43.8 h/yr | 47.66 h/yr |

The run has a note that it "does not sample the feeders of must-stay-on buses", but the verdict does not use it.

**Cause.** `mc_loop_runner._goal_block` judges the sampled hours alone. The study adds the feeders through `critical_feeders` first.

**Fix.** The run adds the feeders as the study does, before the verdict. The screening adds the same hours, and its sentence `feeder_not_counted` goes. Test: data centre, goal 1 h/yr, not met.

**Both sizing loops too.** Same master, data centre, goal 1 h/yr, 2,000 draws, seed 1 (`repro/e13/test_loops_met_without_the_feeder.py`). The coupling loop and the margin loop each stop after their first plan, with status **met**, "confident": 0.365 h (0 to 0.79). The transformer's 43.8 h/yr are not in it. No size of any plant can reach this goal.

## What was done

`services/adequacy/site_shortfall.py` works out a site's shortfall in one place: the grid's own units, the sampled site and the feeders added on top. The hub study, the Monte Carlo run, both loops and the screening read it.

- **One result.** The run gives the study's figure bit for bit on the same draws (`tests/test_site_shortfall.py`).
- **A withheld "met".** Where a load can't be fully supplied without a feed, and that feed's outages are in no figure, the verdict is "not decided" and names the feed (`single_feeds.py`). This is any link, line or transformer without which firm supply can't cover the load in every hour: the largest flow over the ways left, each at its rating. So a second cable that is too small, switched off or not built is no replacement. A feed without outage data does not withhold it; it is named beside the verdict. Counting these feeds is E4-18.
- **Loops.** They do not start when feeders alone keep the goal out of reach, or when a feed that nothing replaces is in no figure (422, naming them). When a loop finds no plan but may build supply behind a feeder that no figure counts, it says "not decided", not "unreachable". It also says "not decided" on a project with common-cause groups, which it does not count (E4-22).
- **The front** still leaves the feeders out; a sentence beside it names them (E4-24).
- **Older records.** `ENGINE_REVISION` 5: a study that says "pass" with such a feed left out is marked out of date; a loop's kept "met" is no evidence for a run's gate.

**Solved templates, goal 1 h/yr, seed 1, up to 2,000 draws:**

| Plan | Run before | Run after | Coupling loop before | after | Margin loop before | after |
|---|---|---|---|---|---|---|
| Microgrid | 0, met | 87.6, missed | met | does not start | refused, no outage data | does not start |
| Microgrid, staged | 0.04, met | 87.6, missed | met | does not start | refused, no outage data | does not start |
| Data centre | 0.50, met | 44.3, missed | met | not decided | met | not decided |
| Data centre, staged | 0, met | 45.2, missed | met | not decided | met | not decided |
| Hydrogen hub | 2.55, missed | the same | unreachable | the same | refused, no outage data | the same |
| Hydrogen hub, staged | 2.73, missed | the same | unreachable | the same | refused, no outage data | the same |
| Ammonia, staged | 0.46, met | the same | met | the same | refused, no outage data | the same |
| Concentrator, staged | 1.54, missed | the same | unreachable | the same | refused, no outage data | the same |

The data centre's loops solve two plans first: of the batteries the plan can size behind the transformer, one is counted and the smoothing one is not. So they say "not decided" and name the transformer.
