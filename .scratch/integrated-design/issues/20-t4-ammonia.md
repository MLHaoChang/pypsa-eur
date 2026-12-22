<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20 T4: ammonia

Status: needs-info; waits for 15, 19
Size: M
Review: GK A2, UX; GK GridSpine for the checks
Blocked by: 15, 19

**Goal:** Two stores in a row, and a plant with a minimum load.

**Files:** run profile and tests of the template; `services/integrated_design/sites/` only if a fact is not enough.

## Conditions

1. Ships without store and tank: the baseline is the least-cost plan without outages.
2. Island data are missing.
3. The delivered share of 97.0 % in the P11 plan is too low (`../state.md`); calculate it again.

## Tests, each with a mutant that fails it

- The baseline serves the contract when nothing fails.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | not this slice |
| Data centre, staged | not this slice |
| Microgrid | not this slice |
| Microgrid, staged | not this slice |
| Hybrid plant | not this slice |
| Hydrogen | not this slice |
| Hydrogen, staged | not this slice |
| Ammonia, staged | **works end to end** |
| Concentrator, staged | not this slice |
