<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 P9a: setting the goal

Status: needs-info; waits for 03 and UX
Size: M
Review: UX
Blocked by: 03

**Goal:** The goal in Guided and Expert, one stored definition.

**Files:** `frontend/src/.../hubDesign/cards/GoalCard.tsx`, `components/reliabilityGoal/`.

## Conditions

1. Design: `pages/design.md` on `claude/integrated-design-pages`.
2. Only missing values are asked, prefilled, with their label and source.

## Tests, each with a mutant that fails it

- Guided and Expert show the same sentence for the same goal.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | goal of its site type proposed |
| Data centre, staged | goal of its site type proposed |
| Microgrid | goal of its site type proposed |
| Microgrid, staged | goal of its site type proposed |
| Hybrid plant | goal of its site type proposed |
| Hydrogen | goal of its site type proposed |
| Hydrogen, staged | goal of its site type proposed |
| Ammonia, staged | goal of its site type proposed |
| Concentrator, staged | goal of its site type proposed |
