<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 47 A failed grid check leads back into the search

Status: plan of 28 December; waits for the GO of GK A2 and GK GridSpine, nobody builds before
Size: PR 0 (S to M), PR 1 (M), PR 2 (cut after both measurements)
Review: GK A2 (search, confirmation, words), GK GridSpine (checks, needs), GK app (stored record), UX
Blocked by: #3351 on master; PR 2 also by 06
Belongs to: 08, condition 12. Builder: P0 by default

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

## PR 0: the checks get a dispatch the site would really run (S to M)

Before PR 1, which would otherwise try dearer sets for nothing. GK GridSpine decides the method.

1. The dispatch for the grid checks holds the project's off-grid rows with all sizes fixed, as `island_survival` does already. A set that cannot hold them is said by name, not as an error.
2. Equal engines that run share their output, as their droop makes them. How: GK GridSpine. It must not change the energy or the yearly cost.
3. The yearly cost shown and the dispatch checked belong to one solve.
4. Test: the data centre's chosen set fails no check; the switchgear stays open, so the design still reads "not decided". Mutants: rows skipped; one engine carries all.

## PR 1: the next cheapest set

1. **Order of a run:** search as today, then the grid checks on its choice, then the confirmation on fresh draws. The confirmation comes last and once, on the set that is proposed; so its draws never help to choose.
2. A set with a **failed** check is ruled out, that set only. The next is what the search's own rule picks from the rows that are left. Nothing is simulated again. No larger set is ruled out with it, and no cheaper one is passed over unchecked.
3. The rule holds with a goal that is "not decided", which is the usual first answer: sets that may reach the goal are tried; a set that misses it is never proposed because it passes the grid checks.
4. An **open** check rules nothing out and is no pass: the set stays the proposal, "not decided", with the check named.
5. **Three ends, each with its own words** (UX):
   - a set without a failed check: the proposal;
   - all sets that may reach the goal fail: "None of the designs on offer passes the grid checks", with the search's first choice, its failed checks and how many sets were checked;
   - time is up: "n of m checked". Never "proven", never "not reachable".
6. The time for the checks is measured on the first one and counted in the run's limit, which stays under 24 h. Stop works between and inside checks, as today.
7. **"Proven" needs more:** every cheaper set either misses the goal for certain or has a failed check on record. A failed check that rests on an assumed value still rules the set out, but then the outcome is not "proven", and the page names the value.
8. Stored: for each set ruled out its units, cost, and the failed checks with value and limit. This changes the record's schema version; a record of the old version is refused as today.
9. A grid check that crashes or was not run rules nothing out and ends the loop.

**Tests, each with a mutant that fails it**

- A made-up site with four sets that reach the goal, checks replaced by a table: cheapest fails, second open, third passes. The second is the proposal. Second fails too: the third.
- A larger set fails and a dearer, smaller one passes: found. Mutant: larger sets ruled out.
- All fail; time is up after two; a stop during the second check: three different ends.
- The confirmation runs once, on the proposal. Mutant: before the checks.
- One set whose first choice passes gives today's result to the last digit.
- The data centre for real: the result agrees with step 0.

## PR 2: what the failed check needs is put on offer

Cut after step 0, with GK GridSpine. For each check that no set passes, one of three:

| Need | Answer | Known today |
|---|---|---|
| more or larger equipment | a unit on offer (06): transformer by number or rating, smoothing battery; reactive power through 09 | the translation from check to need in `study_chain/feedback*.py` and `adequacy/sizing_loop*.py` can be reused, its free sizes cannot |
| another way of running | dispatch that keeps room, with its yearly cost; no purchase | the data centre's two failures are this one: PR 0 |
| neither | named: "nothing on offer cures this" | - |

New units go through the whole search: reliability, dispatch and all checks. Flicker and load swing become checks of the run where the site has such a load; without its data they are open.

## Questions to the gatekeepers

- **GK A2, 1:** is condition 7 right about assumed values? **2:** is it sound that grid checks choose among sets on the drawn figures, with one confirmation at the end?
- **GK GridSpine, 1:** import at 104 % after the loss of a generator: a fault of the design, or of a dispatch that leaves no room? If the second, should the run judge the set on a dispatch that keeps room? **2:** the UPS battery's stored energy: does any unit on offer change it, or does the UPS itself have to be on offer? **3:** is there a check whose failure holds for every other set too, so the loop can end early?

## Templates (ALL-TEMPLATES-1)

| Template | Expected here |
|---|---|
| Data centre; microgrid | works; result as step 0 says |
| Hydrogen; hybrid plant | with 41 |
| The five staged ones | with 39; the loop then rules a set out when it fails in any period |

A site from Guided, the assistant or by hand runs the same loop; nothing here reads a template's name.
