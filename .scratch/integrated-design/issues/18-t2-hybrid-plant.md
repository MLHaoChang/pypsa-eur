<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 18 T2: hybrid plant

Status: needs-info; waits for 10, 16
Size: M
Review: GK A2, UX; GK GridSpine for the checks
Blocked by: 10, 16

**Goal:** The export goal, on a site without a load.

**Files:** run profile and tests of the template; `services/integrated_design/sites/` only if a fact is not enough.

## Conditions

1. "Not decided" until wind and solar have failure data.
2. Goal 97 % (HYBRID-GOAL-1), judged against the failure-free delivery of the baseline as first dimensioned, on the same weather, fixed for every design (issue 16, T4).
3. Needs failure data for wind and solar (30), a cable class for the connection (27) and one money year (29).

## Tests, each with a mutant that fails it

- The baseline without failures: exactly 100 %. The reference is the same number for every design; a unit that delivers nothing changes no share.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | not this slice |
| Data centre, staged | not this slice |
| Microgrid | not this slice |
| Microgrid, staged | not this slice |
| Hybrid plant | **works end to end** |
| Hydrogen | not this slice |
| Hydrogen, staged | not this slice |
| Ammonia, staged | not this slice |
| Concentrator, staged | not this slice |
