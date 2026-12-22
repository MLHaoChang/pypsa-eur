<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 17 T1: microgrid

Status: needs-info; waits for 01, 09, island load flow
Size: M, single then staged
Review: GK A2, UX; GK GridSpine for the checks
Blocked by: 01, 09, island load flow

**Goal:** The whole chain on a site without a grid.

**Files:** run profile and tests of the template; `services/integrated_design/sites/` only if a fact is not enough.

## Conditions

1. A second hospital feeder is on offer. With the sourced data and 1 km of cable it is not needed (feeder 1.95 h/yr, one diesel reaches 2.3, `../spec.md`); at 2 km it is. The length is an input beside the result.
2. All load and the hospital each have their goal.
3. The sea cable delivers nothing in the figures; the result says so.
4. The headline never comes from the energy-cap search, which leaves the feeder out.

## Tests, each with a mutant that fails it

- The search equals brute force with the feeder among the units.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | not this slice |
| Data centre, staged | not this slice |
| Microgrid | **works end to end** |
| Microgrid, staged | works after 15 |
| Hybrid plant | not this slice |
| Hydrogen | not this slice |
| Hydrogen, staged | not this slice |
| Ammonia, staged | not this slice |
| Concentrator, staged | not this slice |
