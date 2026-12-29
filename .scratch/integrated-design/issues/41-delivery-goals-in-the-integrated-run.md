<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 41 Sites whose goal is a delivery, in the integrated run

Status: GO WITH CONDITIONS (GK A2, 24 December) on the goals; cut into slices for #3351 on 29 December, the slices go to GK A2 with the first builder's plan
Size: M, two PRs
Review: GK A2, GK GridSpine, UX for the words
Blocked by: #3351 on master; 16 part 1. 02 (G1) and #3120 are on master

**One run (planning lead, 28 December).** "The integrated run" here is the run users start: #3351, `services/integrated_design/engine.py`. This issue was first written for the sizing in rounds (`/chain-feedback`, `adequacy/sizing_loop_runner.py`), which plans with free sizes and gets no page of its own. Nothing here is built into that loop any more; what has to go is the refusal of goals on a product or on export in `engine.refuse` (`not_judged`), and a site without electrical load in `read_site`.

**Goal:** The integrated run judges the goal the site has: hours for a load, a delivered share for a product or for export. The hybrid plant has no load and is refused today; its goal is 97 % of the energy it would deliver without failures (HYBRID-GOAL-1).

**Not this issue:** the simulation of lost products (16) and the pages (12, 13).

## Conditions

1. The run asks the site which goals it has (G1's facts), never for a template name. Several goals: one missed = missed; none missed but one not decided = not decided. All that fail are named, not only the worst.
2. A goal on hours uses today's reliability check. A goal on delivery uses `product_reliability.py` (16). A site with both runs both. Both are judged for every set on the same outage histories.
3. **A connection without a load behind it is no error.** The checks of the connection take the flow in both directions. A check that only makes sense with a load reads "does not apply", with the reason, never "passed", and does not count as passed in the run's summary.
4. The run takes the sizes as they are (#3351); transformer and cable are checked for the larger of import and export, in MVA. Larger ones come from the units on offer (06), not from a sizing in the run.
5. A missed delivery goal is answered by the search over the units on offer, like missed hours. "Not reachable" only as the search says it today: every set on offer simulated, none reaches it.
6. The hybrid plant's reference is the delivery without failures of the site as first dimensioned, on all hours and the same weather, stored once and the same for every set (16, T4). Beside it stands what the set itself would deliver without failures; else a set that grew hides its failures. A share above 100 % is shown, not capped.
7. A delivery contract that is still a placeholder is no goal; the start check asks for it (46).
8. Missed because an amount ran out while another product was made up: "not decided" (16).

## Slices

Each ends with a template that a user can run. None before #3351 is on master and 16 part 1 gives the figure of that template.

| Slice | Content | Template it opens | Size | Needs |
|---|---|---|---|---|
| 1 | a product target gets its figure from `product_reliability.py` for each set; words and record; the refusal goes for this case only | hydrogen, one year | M | #3312, #3422 |
| 2 | a site without electrical load; export as the goal; checks of the connection in both flow directions, "does not apply" where they need a load | hybrid plant | M | 1, #3120 (on master) |
| 3 | several goals on one site: worst decides, all that fail are named | a made-up site; concentrator with 39 | S | 1 |
| 4 | electrolyser, store, tank and process units on offer, with whole sizes, prices and failure data | hydrogen: a missed goal gets an answer | M | 1, 06, 30 |

- Until slice 4, only generators and batteries that the project may build are on offer. A missed product goal then reads "not reachable with what is on offer", and the page names the units that are not offered.
- A target of a kind not opened yet keeps its refusal by name. No slice drops a goal silently.
- The staged hydrogen, ammonia and concentrator sites follow with 39, with no slice of their own here.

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
