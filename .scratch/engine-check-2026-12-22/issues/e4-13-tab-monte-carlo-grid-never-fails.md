<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-13 — The Monte Carlo run on the Reliability tab takes the grid's own units as never failing

Status: done (#3497)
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

## Decided and built

Three pull requests. The first counts these outages, the second stops a "met" where something that can fail is in no figure at all (E4-23's feeds, a project's common-cause groups and maintenance windows in the loops).

**First.** One function, `services/adequacy/site_shortfall.draw`, simulates the site for the hub study, the tab's run and both loops: its own fleet, the grid behind the import link with that grid's outages, and the feeders of loads that must stay on.

- The simulation of both sides now draws common-cause groups and maintenance windows too, so the tab's run keeps them.
- A loop does not start where feeders alone take more hours than the goal allows, or where their hours are not known, unless a solve may build something there. The reason stands where the verdict would.
- The hub study's figures do not change, so no stored study is marked out of date.
- The capacity credits still left feeders and the grid's units out, and the run said so. The third part changes this.
- The screening still leaves the feeders out and says so. It counts them with E4-23, which reads every single feed.

**Second.** `services/adequacy/single_feeds.py` finds each line, transformer or link inside the site that has outage data, that a load can't do without, and whose outages no figure counts.

- "Met" stands only where the goal holds with such a branch out for its whole time out of service, in every investment period. The verdict names the branch, its hours and what to do.
- "Can't do without" is worked out for each branch: firm supply over the ways that remain must carry every load's highest demand, with losses, the reactances of lines in a ring, the fuel a plant gets, sizes per investment period, and only the ways open in each hour.
- A branch without outage data doesn't hold a "met" back. The verdict names it beside itself.
- A stored study with a "met" on such a site reads out of date. So does the "met" of a search that an assistant's run kept. A kept search holds no mark from before, so there the "met" also ends where the first part or E4-22 counts something: feeders of loads that must stay on, the grid behind an import, common-cause groups and maintenance windows.
- A loop asks this in the background before its first solve. Where a branch alone breaks the goal, it ends as "not decided" without a solve and says why.
- The check stops with the run. After 10 minutes for one plan it names each branch still in doubt, and says that it stopped.
- None of the eight templates with a load to supply has such a branch, so none loses a "met".

**Still open.**

- Two independent failures at once: two parallel lines, or a branch and the engine behind it. Two lines at 5 % each are out together for 21.9 h/yr, and nothing says so on a site without loads that must stay on (`hub_parts` counts it on the others, for links).
- The capacity credits leave feeders and the grid's units out, and say so.

**Third.** The capacity credits, of one asset and of the portfolio, are worked out on the site that the run simulates (`site_shortfall.for_credits`).

- Each trial is a changed site: the asset keeps its place with 0 MW, so every other unit draws the same outages, and the firm block comes off the load. On a site without a grid side or feeders each credit stays the same, bit for bit.
- The firm block stands where the asset stood. Behind a drawn feeder it carries the load there, and the rest leaves through the feeder with its limits. A group's block is split by what its members have at each place in the period.
- Feeders counted in closed form cut their load off whatever the fleet does. So the fleet's shortfall counts only for the share of each hour in which they are in, and the hours shown beside a credit hold both. They are added hour by hour, while the run takes feeders and fleet as independent over a period, so the two can differ a little.
- Feeders with only an upper limit are in no credit, and the run names them.
