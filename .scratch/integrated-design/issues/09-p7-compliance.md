<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 P7: grid checks on the final design

Status: needs-info; waits for 01, GridSpine 02, 03, 17
Size: M
Review: GK GridSpine, second pass
Blocked by: 01, GridSpine 02, 03, 17

**Goal:** One verdict for this design with this control strategy, and a limit or remedy for each failed check.

**Files:** `services/integrated_design/compliance.py` (new), `control_strategy.py`, `campus_island_cuts.py`.

## Conditions

1. Which checks apply follows from site facts, not from the template: `site-types.md`, section "Grid checks", once GK GridSpine has confirmed it.
2. A check that has no meaning says "does not apply" with the reason. Today the microgrid passes checks of a grid connection that delivers nothing.
3. The engine's own words (`not_rated`, `not_rechecked`) are translated to "unknown", never to a pass.
4. Each failed check names the limit for the search or the remedy.
5. Known faults to clear first: the control strategy says "Run the campus study first" after a finished study on the microgrid and the hybrid plant; no fault level at the site bus on hydrogen, ammonia and concentrator. Both are with GK GridSpine.

## Tests, each with a mutant that fails it

- One design that fails on voltage: the next round contains the limit and passes.
- A run that stopped early never passes on the rows it wrote.
- The user's own campus study is unchanged after the run.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | works |
| Data centre, staged | works, per period |
| Microgrid | island checks; connection checks do not apply |
| Microgrid, staged | the same, per period |
| Hybrid plant | as a generating plant; cable class missing |
| Hydrogen | as a demand site; fault level missing |
| Hydrogen, staged | the same, per period |
| Ammonia, staged | as a demand site, per period; fault level missing |
| Concentrator, staged | as a demand site; mill starts dip the voltage by 30 % against 3 %; fault level and transformer class missing |
