<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 P1: the goal

Status: in the pages' PRs 5a (stored goal) and 5b (page), `pages/build-plan.md` on `claude/integrated-design-pages`; 5a after #3119
Size: M
Review: GK A2, GK app
Blocked by: 01, 02 (G1)

**Goal:** One stored goal with several targets, what is minimised, sustainability and limits, with proposed defaults and their source.

**Files:** `services/adequacy/reliability_goal.py`, `study_chain/basis.py`, `SolverConfig` fields.

## Conditions

1. The stored goal is the `Goal` of `contracts.py`; Guided and Expert edit the same one.
2. A target without meaning for the site is refused, never shown as 0.
3. Defaults, by the table below: 3 h/yr for sites that serve a load as such (not hydrogen or ammonia; critical load only on the two microgrids); 99 % of the contracted yearly amount for products (PRODUCT-GOAL-1); 97 % of the energy the hybrid plant would deliver with no failures (HYBRID-GOAL-1), marked assumed, with the note that its sources count time and that the reference is fixed on the baseline (`../spec.md`). A default never overwrites the user's value.
4. A project with today's single goal reads the same as before.
5. Only reliability, investment and CO₂ targets that an engine can judge are offered; the others stand under "Not yet available". A target for the number of outages is offered only once issue 04 counts them by its condition 5.

6. **The proposed goals come from `site_facts.proposed_targets`** (#3322), never from a second list. The PR that connects the page (after #3144, #3322, #3313) also does this:
   - A proposed goal stricter than the user's own looser one for all load is shown but not ticked.
   - Where a product or goal of the site is left out (amount is still a placeholder, grid not known), the page says so and why. A goal that just disappears reads as "nothing to reach".

## Tests, each with a mutant that fails it

- A project saved by master opens with its goal unchanged.
- Two targets at once, one missed: the goal is missed.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | 3 h/yr |
| Data centre, staged | 3 h/yr |
| Microgrid | 3 h/yr, all load and hospital |
| Microgrid, staged | 3 h/yr per period, all load and hospital |
| Hybrid plant | 97 % of failure-free delivery, judged with 16 |
| Hydrogen | 99 % hydrogen, judged with 16 |
| Hydrogen, staged | 99 % hydrogen per period, judged with 16 |
| Ammonia, staged | 99 % ammonia per period, judged with 16 |
| Concentrator, staged | 3 h/yr load; 99 % concentrate, judged with 16 |
