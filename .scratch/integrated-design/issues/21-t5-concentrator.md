<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 T5: concentrator

Status: needs-info; waits for 15, 20
Size: M
Review: GK A2, UX; GK GridSpine for the checks
Blocked by: 15, 20

**Goal:** Load and concentrate, with the ore stockpile.

**Files:** run profile and tests of the template; `services/integrated_design/sites/` only if a fact is not enough.

## Conditions

1. All three periods solve in 142 s (P11's author).
2. The simulation gives hours over the 18 years a period stands for; show them per year (8.4 h/yr, as the certificate).
3. Crushers and mills need failure data.

## Tests, each with a mutant that fails it

- The figure of the outage simulation equals the certificate's.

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
| Ammonia, staged | not this slice |
| Concentrator, staged | **works end to end** |
