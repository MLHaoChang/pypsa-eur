<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 41 Sites whose goal is a delivery, in the integrated run

Status: GO WITH CONDITIONS (GK A2, 24 December); target changed to #3351 on 28 December, the conditions stay
Size: M, two PRs
Review: GK A2, GK GridSpine, UX for the words
Blocked by: #3351 on master; 16 part 1. 02 (G1) and #3120 are on master

**One run (planning lead, 28 December).** "The integrated run" here is the run users start: #3351, `services/integrated_design/engine.py`. This issue was first written for the sizing in rounds (`/chain-feedback`, `adequacy/sizing_loop_runner.py`), which plans with free sizes and gets no page of its own. Nothing here is built into that loop any more; what has to go is the refusal of goals on a product or on export in `engine.refuse` (`not_judged`), and a site without electrical load in `read_site`.

**Goal:** The integrated run judges the goal the site has: hours for a load, a delivered share for a product or for export. The hybrid plant has no load and is refused today; its goal is 97 % of the energy it would deliver without failures (HYBRID-GOAL-1).

**Not this issue:** the simulation of lost products (16) and the pages (12, 13).

## Conditions

1. The run asks the site which goals it has (G1's facts), never for a template name. Several goals: one missed = missed; none missed but one not decided = not decided. All that fail are named, not only the worst.
2. A goal on hours uses today's reliability check. A goal on delivery uses `product_reliability.py` (16). A site with both runs both. A cut for the load changes the plan, so the delivery is judged again on the final plan, never carried over from an earlier round.
3. **A connection without a load behind it is no error.** The checks of the connection take the flow in both directions. A check that only makes sense with a load reads "does not apply", with the reason, never "passed", and does not count as passed in the run's summary.
4. The transformer and the cable are sized for the larger of import and export in each period, in MVA.
5. **What a failed delivery goal may ask for:** a smaller share cannot be cured by a cut on unserved load. The run stops instead of solving the same plan again and says "reached", "not reached with this plan" or "not decided"; more units come from the search (08). It never says that the goal is out of reach.
6. The hybrid plant's reference is the delivery without failures of the first plan, per period, on all hours and the same weather, stored once and the same in every round (16, T4). Beside it stands what the current plan would deliver without failures; else a plan that shrank reads as unreliable and one that grew hides its failures. A share above 100 % is shown, not capped.
7. A delivery contract that is still a placeholder is no goal; the run asks for it.
8. Missed because an amount ran out while another product was made up: "not decided" (16).

## PRs

| PR | Content |
|---|---|
| 1 | goals by the site's facts; a connection without load; both flow directions |
| 2 | the delivered share as a check of the run; record and words |

## Values that must come out

- Hybrid plant without failures: exactly 100 %. One transformer out p of the year, made-up site with constant wind: 1 - p. The same with a store behind the connection that covers part of each outage: more than 1 - p, by exactly the store's energy per outage.
- A made-up site with a load and a product: the goal that fails decides. Mutant: the product is skipped.
- Sites with a load only: unchanged to the last digit.

## Templates (ALL-TEMPLATES-1)

| Template | Goal judged in the run |
|---|---|
| Data centre, microgrid, both forms | hours; unchanged |
| Hybrid plant | 97 % of the possible delivery |
| Hydrogen; hydrogen, staged; ammonia, staged | 99 % of the contract, per period |
| Concentrator, staged | hours for the load and 99 % of the concentrate |
