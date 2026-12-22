<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 13 P9b: the result page

Status: needs-info; waits for 01
Size: M
Review: UX
Blocked by: 01; 05, 08, 11 for the later blocks

**Goal:** The answer first (RESULT-PAGE-1): answer, before and after, what to add, cost curve, grid checks.

**Files:** `frontend/src/pages/results/integrated/`.

## Conditions

1. P0's third PR builds the first version; this package adds causes, frequency, quick estimate, resume and "Use this design".
2. Two separate marks: the reliability goal, and validated or not.
3. The unit follows the goal: hours, share of the contract, MWh.
4. Sets that break a project rule are marked on the curve; the cheapest set without the rule stands beside the answer.
5. P6's curve replaces today's front on this page; the front stays in Expert until the curve carries CO₂.

## Tests, each with a mutant that fails it

- Every state of the design has a picture that UX has seen.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | hours |
| Data centre, staged | hours, per period |
| Microgrid | hours, hospital by itself |
| Microgrid, staged | hours per period, hospital by itself |
| Hybrid plant | share of the failure-free export |
| Hydrogen | share of the contract |
| Hydrogen, staged | share of the contract, per period |
| Ammonia, staged | share of the contract, per period |
| Concentrator, staged | hours, and share of the contract |
