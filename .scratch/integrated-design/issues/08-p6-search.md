<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 P6: the search

Status: needs-info; waits for 05, 06
Size: M
Review: GK A2
Blocked by: 05, 06; 07 for the final figure

**Goal:** The cheapest units that reach every target within all limits, with the curve and what each unit brings.

**Files:** `services/integrated_design/search.py`, `services/solver/unit_choice.py` (new).

## Conditions

1. Every offered set is simulated up to a measured limit. Above it: cheapest first, a miss rules out smaller sets, checked as it runs. The outcome then reads "cheapest found, not all sets simulated", never "proven" (V12).
2. A set counts only when its dispatch solve is optimal and sheds no load.
3. A failed grid check rules out that design only. It becomes a limit for all designs only where the limit is shown to hold for every design. A frequency cut (least inertia, headroom or droop gain) is found at one design and may exclude a cheaper one that passes (E8-39: 382.9, 327.4 or 268.2 MW of battery for one site, by the start). So the search sets sizes itself from the units on offer, checks each candidate from the cheapest up, and uses a cut only to choose what to try next. It does not call `campus_island_cuts.apply_loop`.
4. What each unit brings: the figure without it. These do not add up and are never shown as shares.
5. Not reachable: the closest set, the goal that blocks, and the nearest value that can be reached.
6. CO₂, renewable share and hourly matching are limits of the search.
7. Equal cost is decided by a fixed rule.
8. When a set that misses without load flow may be dropped before the full check (GK A2, V2). Compare the figure without any branch or feeder outage, since switching can win that part back. No stores, or one store and an energy goal: no margin. Hours or events with stores: the margin is the upper end of the sum over the branch groups of probability x hours saved, counting only draws that got better, from the dispatch without load flow. Drop only when the low end minus the margin is above the goal. No fixed percentage.

9. **Electrical equipment, handed to the joint optimisation and back** (its plan: `.scratch/campus-joint-choice/plan.md` on `claude/campus-joint-choice`).
   - Handed over, as lower limits per place: the number of parallel transformers, feeders and connections, the rating each one needs when the others are out, and the board layout. It may choose type and a larger size, never remove a unit.
   - Handed back: the full list with number, rating, type and cost. If a figure the simulation read has changed (number, rating, failure class such as above or below 10 MVA, length, connections per board), the set is simulated again with it before a figure is shown. The design's id changes with it.
   - Its cost is part of the set's cost, so the ranking of close sets can change: ranked again, with the rule of condition 7.
   - P7 (issue 09) runs on that list, not on a sizing of its own.
10. **It replaces the energy-cap and reserve-margin loops as the way back from a missed goal.** Acceptance cases, from the chain check (`.scratch/engine-check-2026-12-22/e7-chain.md`, section (b), on `claude/engine-check-e7-chain`):
    - Microgrid as shipped misses its goal (E7-06): the search ends with a set that reaches it, or "not reachable" or "not decided" with the reason. It never refuses because of a supply behind an open tie (issue 01, condition 11).
    - Data centre as shipped (asset-investment 09): the loop read "met" at 1.25 h/yr beside 44.4 h/yr in the study. Search, baseline and certificate give one figure for one design, feeders and transformer included.
    - Outage hours: the plan's figure and the study's agree (E7-02: 0.0 against 138.55 h/yr).

11. **A single transformer is judged like any other number (E6-15).** The investment step asks two or more units to carry the load when one fails, but not a single one, so with 63 MVA on offer both data centres would get one unit and no warning. In the search the outage of the only unit is simulated and a spare competes on cost. Before that, in today's investment step: one unit stays allowed and the result says "no spare: if this transformer fails, its load is out until it is repaired". 63 and 80 MVA enter the library only when the search does this.

12. **A failed grid check leads back into the search** (28 December). #3351 judges the chosen set and stops there: on the data centre two checks fail and nothing follows. The way back, at most a stated number of rounds:
    - The failed check says what the next sets need. The translation from check to need exists in the sizing in rounds (`study_chain/feedback*.py`, `adequacy/sizing_loop*.py`); it is reused, its planner with free sizes is not.
    - A need is met by units on offer (06), never by a free size: firm power by engines, a transformer by number or rating, reactive power by the joint choice of electrical equipment (condition 9), flicker and load swing by a smoothing battery, the import by storage.
    - It only decides what to try next (condition 3). Every new set runs through reliability and all grid checks again, and the cheapest set that passes is the answer.
    - No unit on offer meets it: the check is named with what is missing, "not reachable with what is on offer".
    - Flicker and load swing are judged checks of the run where the site has such a load; without its data they are open, naming it.
    - Test: the data centre's import at 104 % when one generator is lost. The next set carries it, or the result says that none on offer does. Mutant: the failed set is offered again.

## Tests, each with a mutant that fails it

- Brute force on every template with a goal, for four goal values.
- A case where a larger set is worse: found, all sets tried.
- The same input twice gives the same design.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | works |
| Data centre, staged | with 15 |
| Microgrid | works, feeder included |
| Microgrid, staged | with 15 |
| Hybrid plant | with 16 |
| Hydrogen | with 16 |
| Hydrogen, staged | with 16 |
| Ammonia, staged | with 16 |
| Concentrator, staged | load goal with 15; product with 16 |
