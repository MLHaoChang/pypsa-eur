<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-61 A period without critical load raises the reserve margin of all periods

Status: ready-for-agent
Rank: A (sizes and costs can be much too high; safe side)
Review: GK A2 + second pass
Blocked by: #3359
Builder: umu8HVeYLgwxhyGRNU
Source: second pass on #3359, 25 December 2026; the batch has it too

## Problem

A period without any critical load is given the highest cover of the other periods, held against its own small peak. The plan has one reserve margin, so every period plans with that ratio.

## To do

1. A period without critical load asks for no cover.
2. Look for the same shape with a very small critical load: the ratio must come from the period that needs the cover, not from a small divisor.

## Acceptance

- [ ] A plan with one period without critical load gets the margin of the others, unchanged.
- [ ] All nine templates before and after: margin, sizes, cost.
