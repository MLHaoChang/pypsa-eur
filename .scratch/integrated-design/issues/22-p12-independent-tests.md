<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 22 P12: independent tests

Status: ready-for-agent; in work
Size: M
Review: GK A2
Blocked by: -

**Goal:** Tests written from the method, by someone who does not write the engine.

**Files:** tests only.

## Conditions

1. No import of the module under test in the reference calculation.
2. RBTS data from the 1989 paper or its reprint in Billinton and Li (1994), appendix A.2 (GK A2 (14) compared the tables), not from memory. PR #3130.
3. A published value counts only for what changes its figure: switch the feature off and the test must go red.

## Tests, each with a mutant that fails it

- Small network by brute force.
- RBTS, generation and composite.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | does not differ by template |
| Data centre, staged | does not differ by template |
| Microgrid | does not differ by template |
| Microgrid, staged | does not differ by template |
| Hybrid plant | does not differ by template |
| Hydrogen | does not differ by template |
| Hydrogen, staged | does not differ by template |
| Ammonia, staged | does not differ by template |
| Concentrator, staged | does not differ by template |
