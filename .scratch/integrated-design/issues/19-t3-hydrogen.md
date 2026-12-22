<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19 T3: hydrogen

Status: needs-info; waits for 10, 16
Size: M, single then staged
Review: GK A2, UX; GK GridSpine for the checks
Blocked by: 10, 16

**Goal:** Product and store, with the electrolyser as an upgrade.

**Files:** run profile and tests of the template; `services/integrated_design/sites/` only if a fact is not enough.

## Conditions

1. Unit sizes of electrolysers matter: 5 x 15 MW and 1 x 60 MW differ in the example of `../spec.md`.

## Tests, each with a mutant that fails it

- The three upgrades of the example, on the real engine, with the same draws.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | not this slice |
| Data centre, staged | not this slice |
| Microgrid | not this slice |
| Microgrid, staged | not this slice |
| Hybrid plant | not this slice |
| Hydrogen | **works end to end** |
| Hydrogen, staged | works after 15 |
| Ammonia, staged | not this slice |
| Concentrator, staged | not this slice |
