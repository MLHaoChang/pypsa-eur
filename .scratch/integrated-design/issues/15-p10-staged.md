<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 P10: several purchase years

Status: needs-info; waits for 05, 06
Size: M
Review: GK A2
Blocked by: 05, 06, the PR of REAL-RATE-1; beside 08

**Goal:** The search decides what to buy and when.

**Files:** `services/integrated_design/stages.py` (new), called by `search.py` and `design_reliability.py`.

## Conditions

**Old projects (REAL-RATE-2 and -3, owner):** a saved template project with 7 % and inflation 0 is corrected when it is opened, says so once, and can be set back for good. A project set back keeps its 7 %: the search uses the project's own stored rate, never a fixed 4.902 %.

**Battery life:** the sizing takes 25 years of cell life, the finance step 7 to 12 (GK finance, 22 December). Wait until that is corrected, or mark every baseline and ranking with a battery as provisional.

1. The goal holds in every period, with the battery as it is at the end of the years the period stands for (V13).
2. A battery fades; dispatch and reliability see the faded one.
3. Sets are ranked on one fixed cost basis, the discounted one. Costs per purchase year; investment is reported per year and as one figure whose basis (discounted or not) is named.
   The records of P0 (#3098) rank by the plain sum: this package adds optional fields for the discounted figure, its base year and rate, and ranks by it.
4. The number of sets grows with the periods: measure, then set the limit of issue 08.
5. The baseline of a template that ships below its load comes from a solve.
6. **One rate (REAL-RATE-1, owner, 22 December; ruling of the finance gatekeeper).** The baseline solve and the ranking of sets use the same rate on the same money: 4.902 % real on constant money, or escalated costs at 7 %. Never a mix. P10 takes no baseline from the staged solve until the solve's rate is settled. Today the sizing solve uses constant prices at 7 %, the finance step a real 4.902 %. Builder: session_01G7qCumEwsdzNh8QZrFyFjR, plan with GK finance (3) and GK A2 (12).

## Tests, each with a mutant that fails it

- Three periods, two units, against brute force.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | does not apply: one period |
| Data centre, staged | works |
| Microgrid | does not apply: one period |
| Microgrid, staged | works; baseline from a solve |
| Hybrid plant | does not apply: one period |
| Hydrogen | does not apply: one period |
| Hydrogen, staged | with 16; baseline from a solve |
| Ammonia, staged | with 16; baseline from a solve |
| Concentrator, staged | works for load |
