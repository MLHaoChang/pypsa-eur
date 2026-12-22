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
3. A failed grid check rules out that design only, or sets the limit the check names.
4. What each unit brings: the figure without it. These do not add up and are never shown as shares.
5. Not reachable: the closest set, the goal that blocks, and the nearest value that can be reached.
6. CO₂, renewable share and hourly matching are limits of the search.
7. Equal cost is decided by a fixed rule.
8. When a set that misses without load flow may be dropped before the full check (GK A2, V2). Compare the figure without any branch or feeder outage, since switching can win that part back. No stores, or one store and an energy goal: no margin. Hours or events with stores: the margin is the upper end of the sum over the branch groups of probability x hours saved, counting only draws that got better, from the dispatch without load flow. Drop only when the low end minus the margin is above the goal. No fixed percentage.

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
