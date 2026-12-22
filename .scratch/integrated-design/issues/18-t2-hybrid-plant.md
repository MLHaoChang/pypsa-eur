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
2. Judged against the same plant without failures, on the same weather.
3. Needs failure data for wind and solar, a cable class for the connection, and one money year; each is an issue of its own if missing at the start.

## Tests, each with a mutant that fails it

- No failures: 100 % by definition, exactly.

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
