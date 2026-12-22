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

1. All three periods must solve in the time of the long run; one takes 43 s (P11's author).
2. Its shortfall is about 8.5 times too high today; E4-03 is the suspect.
3. Crushers and mills need failure data.

## Tests, each with a mutant that fails it

- The connection alone gives about 17.5 h/yr (0.2 % of the year).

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
