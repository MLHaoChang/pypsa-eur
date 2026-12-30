<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 47 A failed grid check leads back into the search

Status: GO with conditions from GK A2 and GK GridSpine (28 December, on 6bcf41b5f2); their conditions are in the text below. #3351 is on master since 29 December
Size: PR 0 (S to M), PR 1 (M), PR 2 (measured on both: waits, see Microgrid)
Review: GK A2 (search, confirmation, words), GK GridSpine (checks, needs), GK app (stored record), UX
Blocked by: PR 0: #3541. PR 1: PR 0 and 49. PR 2 waits
Belongs to: 08, condition 12. Builder of PR 0: session_01G7qCunoftmTtM1dH9Vtz54

**Goal:** The run proposes the cheapest design that reaches the goal **and** fails no grid check, or says that none on offer does.

**Today (#3351 @405e0caa):** the search picks one set, the campus study judges it, and the run ends. From the PR's own runs:

| Template | Chosen set | Fails |
|---|---|---|
| Data centre | 4 generators, second transformer; 70 sets on offer | without the grid: stored energy of the UPS battery in 9 hours; loss of a generator: import at 104 % |
| Microgrid | 1 diesel; 80 sets on offer | without the grid: loss of a unit, load step, loss of PV in 9 hours |

On offer are generators and batteries that the project may build, and a second equal transformer. Whether any of the 70 or 80 sets passes is not known.

## Step 0: measure before building (S, throwaway script on #3351)

The grid checks on **every** set that may still reach the goal, both templates. About one minute a set on the data centre, so about an hour. Per set: each check, its value and its limit.

- Some set passes: PR 1 alone gives a design that fails no check.
- None passes: PR 1 only says so, honestly, and PR 2 decides whether the design can ever pass. Then PR 2 starts at once.

### Result for the data centre (28 December, #3351 @405e0caa, all 70 sets)

**No set passes, and buying more doesn't help. Both failures come from the dispatch that the checks are given, not from the units.**

| Sets | Cost, EUR million | Hours short a year | Fails |
|---|---|---|---|
| chosen: 4 generators, second transformer | 25.3 | 0.05 (0 to 5.98) | UPS energy in 9 hours; import 104.3 % |
| the same with 1 to 6 batteries | 30.2 to 54.5 | 0.05 (0 to 6.12 to 6.84) | the same two, to the last digit |
| 4 generators, one transformer (0 to 6 batteries) | 23.3 to 52.5 | 21.5 (from 13.3) | UPS energy; loss of the transformer cuts off 37.5 MW; import 105 % |
| 3 generators | 17.4 to 48.7 | 0.06 with, 21.5 without second transformer | as above; also breaks the project's off-grid rule |
| 0 to 2 generators | 0 to 42.9 | 0.26 to 36.8 | restart after a blackout stops after 7, 9 or 10 of 11 load blocks; import 104 or 105 %; off-grid rule |

Only the seven sets with 4 generators and the second transformer may still reach 3 h/yr. In every set the switchgear is open: no rating is entered.

**Why, tried on the chosen set, same yearly cost of 47.174 million each time:**

| Change in the dispatch given to the checks | UPS energy | Import after loss of a generator |
|---|---|---|
| none | fails: the UPS is **empty** all year (0 MWh) | fails, 104.3 % |
| the UPS four times as large | fails, still empty | not tried alone |
| the project's own off-grid rows held (`island.py`, `check=True`) | **passes**, the UPS stays at 6.59 MWh | fails |
| no engine above half load, so two share the 9 MW (4 + 5) at the critical hour | fails | **passes** |
| UPS full (set by hand) and the engines sharing | **passes** | **passes** |

- `grid_checks.run` asks for the off-grid rules, but the solve skips their rows when every size is fixed (`dispatch_only`). So nothing keeps energy in the UPS.
- The solve puts all 9 MW on one of several equal engines. Its loss then falls on the import alone.

Scripts: `repro/grid_checks_every_set.py`, `grid_checks_own_rows.py`, `grid_checks_shared_load.py`.

## PR 0: the checks get a dispatch the site would really run

**Part A, the off-grid rows, belongs to #3351** (GK GridSpine's NOT OK of 28 December there): held with all sizes fixed; a set that cannot hold them fails this check or is "not decided" with the solver's reason, never "does not serve its load"; where the project has the rows switched off, the page says so.

**Part B, room on the import (S to M), is PR 0:**

Method decided by GK GridSpine (29 December):

1. **In the solve,** a row per hour and per source behind the import (engine, battery, PV, process unit that feeds in): import + output of that source <= what the import carries. Limit: the **transformer's rating** in MW at the reactive power of that hour; the load flow has the last word. No solution with the row: solve without it, and the check fails with that reason.
2. **After the solve,** equal engines share equally over the smallest number that keeps point 1 and each one's minimum load. Equal: same bus, size, running cost, efficiency, availability in that hour and electrical data. The sum per hour is unchanged. If no number fits, the hour stays as solved. It is a set point, not droop: with the grid connected, the other engines pick up next to nothing after a loss.
   **Equal grid-forming batteries** (same limits, efficiency, losses and hours of storage) run at the same share of their rating, start charge included (GK GridSpine, 29 December). It costs nothing, since the total stays. No least number in service. Unequal batteries keep their own dispatch. Measure the microgrid with 2 new batteries, hours 40 and 136; if one still fails, GK GridSpine gets the active and reactive power and the losses of each battery there and decides on a row. No general margin for reactive power now.
3. **One solve** for the ranking, the cost shown and the grid checks, rows and room included.
4. The page says that the contracted power is exceeded after a loss (data centre: about 44 to 45 MW against 40). **Owner, IMPORT-AFTER-LOSS-1 (29 December):** the transformer's rating holds in the minutes after a loss, not the contracted power, and the page says so.
5. **Part A applies to the design run only,** named in the PR. Every other solve with fixed sizes is issue 48. The site as it is today cannot hold the rows on the data centre, so its baseline is solved without them, and the result says so beside the cost difference.
6. Tests: rows and sharing together in one run on the data centre's chosen set (no failed check, still "not decided"); unequal engines; 4 MW in total with a minimum of 3 is not split; a site where room costs money shows a higher yearly cost. Mutants: rows skipped; one engine carries all; sharing below minimum load; cost from another solve.

### Where else the off-grid rows are skipped

`solver/island.py`, `dispatch_only`: when nothing the rows can size is extendable, in a fixed-size run ("sizing off", `_fixed_design`) and in the contingency re-solves (`_ic_operational`). The owner chose this on 12 October: the rows are a sizing standard and could only make an as-built dispatch infeasible.

- **The same fault can show outside #3351:** the grid study reads the stored dispatch. Shown for the data centre with all sizes fixed: the UPS stands at 0 MWh, and the island check fails for it. That is the state of a project after a design is taken into it (45), or after a fixed-size run. Read, not run through the app.
- The contingency re-solves count outages. They stay as they are.
- **Owner, FIXED-RESERVES-1 (29 December):** a normal solve with all sizes fixed keeps the rows; if they can't be kept it runs as today and says so. This replaces the choice of 12 October for the normal solve. Order: issue 48.

## PR 1: the next cheapest set

1. **Order of a run:** search as today, then the grid checks on its choice, then the confirmation on fresh draws. The confirmation comes last and once, on the set that is proposed; so its draws never help to choose.
2. A set with a **failed** check is ruled out, that set only, also when another of its checks is open. Three failures hold for more sets (GK GridSpine), each with a test: the loss of the only transformer in front of a load, for every set without the second one; a fault level above a rating, for every set that contains the failed one; the voltage at the grid connection, for all, so the loop ends. The next is what the search's own rule picks from the rows that are left. Nothing is simulated again. Apart from these, no larger set is ruled out with it, and no cheaper one is passed over unchecked. No set is ruled out on a dispatch that was not asked to keep the rows and the room (PR 0).
3. The rule holds with a goal that is "not decided", which is the usual first answer: sets that may reach the goal are tried; a set that misses it is never proposed because it passes the grid checks. While no set surely reaches the goal, the search picks the closest to it, so the page does not say "the cheapest".
4. An **open** check rules nothing out and is no pass: the set stays the proposal, "not decided", with the check named.
5. **Three ends, each with its own words** (UX):
   - a set without a failed check: the proposal;
   - all sets that may reach the goal fail, and none was left out for time: "None of the designs on offer passes the grid checks", with the search's first choice, its failed checks and how many sets were checked;
   - time is up: "n of m checked". Never "proven", never "not reachable". The same when the search itself left sets out for time.
6. The time for the checks is measured on the first one and counted in the run's limit, which stays under 24 h. Stop works between and inside checks, as today.
7. **"Proven" needs more:** every cheaper set either misses the goal for certain or has a failed check on record. A failed check that rests on an assumed value still rules the set out, but then the outcome is not "proven", and the page names the value and the cost of the set. An assumed **range**: failing at both ends is failed, at one end open, at neither passed. `search_outcome` decides "proven" from the stored rows, not the loop.
8. Stored: for each set ruled out its units, cost, and the failed checks with value and limit. This changes the record's schema version; a record of the old version is refused as today.
9. A grid check that crashes or was not run rules nothing out and ends the loop.
10. The site reaches the goal without a purchase but fails a check: the loop may propose equipment, the outcome is not "not needed", and the page says the purchase is for the grid check. Without a goal the loop doesn't run; the failed checks are shown.
11. The confirmation runs once, with its own seed; if it disagrees, "not decided" and no next set. No grid check may read a drawn figure.
12. "No failed check" is not "passes", and "judged in chosen hours only" stands beside the result until every hour is judged (#3291, #3465).

**Tests, each with a mutant that fails it**

- A made-up site with four sets that reach the goal, checks replaced by a table: cheapest fails, second open, third passes. The second is the proposal. Second fails too: the third.
- A larger set fails and a dearer, smaller one passes: found. Mutant: larger sets ruled out.
- All fail; time is up after two; a stop during the second check: three different ends.
- A cheaper set with an open check, or one that failed on an assumed value, is no proof. Goal reached without purchase but a check fails; no goal: one test each.
- The confirmation runs once, on the proposal. Mutant: before the checks.
- One set whose first choice passes gives today's result to the last digit.
- The data centre for real: the result agrees with step 0.

## PR 2: what the failed check needs is put on offer

Cut after step 0, with GK GridSpine. For each check that no set passes, one of three:

| Need | Answer | Known today |
|---|---|---|
| more or larger equipment | a unit on offer (06): second grid-forming unit (microgrid), transformer by number or rating, smoothing battery; reactive power through 09 | the translation from check to need in `study_chain/feedback*.py` and `adequacy/sizing_loop*.py` can be reused, its free sizes cannot |
| another way of running | dispatch that keeps room, with its yearly cost; no purchase | the data centre's import and its UPS are this one: PR 0. Its cost counts before sets are compared |
| neither | named: "nothing on offer cures this" | - |

New units go through the whole search: reliability, dispatch and all checks. Flicker and load swing become checks of the run where the site has such a load; without its data they are open.

## Microgrid, one year: result (29 December)

#3351 @405e0caa with master merged, the settings of MG-REPAIR-1, off-grid rows held, all 168 hours judged. 78 of 80 sets: the run was stopped at its time limit; 4 diesels with 14 or 15 batteries are missing. Goal: 3 hours short a year. New diesel: EUR 1.37 million each, up to 4; new battery (1 MW, 4 h): EUR 0.97 million each, up to 15.

| New units | Investment, EUR million | Running cost, EUR million a year | Hours short a year, all load | Hours that fail without the grid |
|---|---|---|---|---|
| none | 0 | - | 7.10 (5.74 to 15.8) | can't keep the reserves; 17 MWh not served |
| **1 diesel, today's choice** | 1.37 | 4.65 | 2.07 (1.25 to 8.46) | 128 |
| 2 to 4 diesels | 2.75 to 5.50 | 4.65 | 1.84 to 1.82 | 128 to 130 |
| 1 battery | 0.97 | 4.93 | 5.31 (3.80 to 14.1) | 10 |
| 2 batteries | 1.95 | 4.41 | 3.60 (2.39 to 12.5) | 3 |
| 1 battery, 1 diesel | 2.35 | 4.93 | 1.96 (1.06 to 8.51) | 8 |
| 3 batteries | 2.92 | 3.98 | 3.18 (2.05 to 12.3) | 4 |
| 4 batteries | 3.89 | 3.63 | 2.59 (1.57 to 11.8) | 2 |
| 5 batteries | 4.87 | 3.36 | 2.03 (1.11 to 11.4) | 1 |
| **6 batteries** | 5.84 | 3.15 | 1.99 (1.08 to 11.5) | **0** |
| 7 to 15 batteries | 6.81 to 14.6 | 3.01 to 2.76 | 1.95 to 1.84 | 0 |

- **Every checked set with 6 or more batteries has no failed check, with any number of diesels; every set with fewer has one.** Critical load: 1.82 hours in every set. No set surely reaches the goal: all ranges end above 3. Switchgear and the loss of one unit or branch stay open in all of them.
- So PR 1 alone would propose 6 batteries for EUR 5.84 million. **Most of that money cures a gap in the dispatch, not in the equipment:**

| Failure | Cause | Tried |
|---|---|---|
| no new battery: 128 hours | one battery forms the grid; when it trips, nothing does | needs a second one: equipment |
| loss of PV, 1 to 5 new batteries | frequency settles 1.03 to 1.16 Hz off, limit 1 Hz. The rows keep enough **power** for the loss. They don't ask that the batteries' **droop** holds the frequency: 2 % gives 1 MW per MW of battery and Hz, so 11 MW with 5 new ones, and 11.3 MW of PV is lost | PV held at 97 % of that gain: **passes** with 1, 3, 4 and 5 new batteries, for at most EUR 0.02 million a year |
| 2 new batteries, 2 more hours | the solve charges one of them at its full 1 MW and leaves the others at 0 or almost 0; it is overloaded | not cured by the row or by a larger loss reserve; sharing between batteries not tried, now in PR 0 |
| "the plan reserves too little" (2 batteries) | losses 0.026 MW, 0.025 entered | 0.03: the message is gone, the failing hours stay |

- **1 battery and 1 diesel are a candidate: EUR 2.35 million** instead of 5.84, no failed check with PV held at 97 % of the gain. It is not the answer before 49 is built and this set is judged with it. Running cost 4.95 million a year, 1.96 (1.06 to 8.51) hours short. One battery alone passes too (0.97 million), at 5.31 (3.80 to 14.1) hours, so it misses the goal. Order of the row: issue 49.
- Droop (2 %) and the limit of 1 Hz are assumed values in the template (PARAM-REVIEW-1).
- **Cheapest to buy is not cheapest to run:** 6 batteries cost EUR 3.5 million more than 1 battery and 1 diesel and save 1.8 million a year in running cost. Battery wear and fixed O&M of the new units aren't checked in this difference.

**What this means for the PRs:** PR 1 is enough for the microgrid, after 49. From PR 2 the microgrid needs nothing new on offer; the data centre neither, after PR 0. PR 2 waits until a site shows a need for equipment that isn't on offer.

Scripts: `repro/grid_checks_every_set.py`, `microgrid_steady_frequency.py`.

## Templates (ALL-TEMPLATES-1)

| Template | Expected here |
|---|---|
| Data centre; microgrid | works; result as step 0 says |
| Hydrogen; hybrid plant | with 41 |
| The five staged ones | with 39; the loop then rules a set out when it fails in any period |

A site from Guided, the assistant or by hand runs the same loop; nothing here reads a template's name.
