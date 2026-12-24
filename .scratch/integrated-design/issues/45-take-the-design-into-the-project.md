<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 45 Take the design into the project ("Use this design")

Status: plan, GK app and GK finance review; found by the planning lead, 24 December
Size: M
Review: GK app, GK finance, UX, Security
Blocked by: 01 (#3351), Run page (PR 6)

**Goal:** With one click the chosen design becomes the project's own units, so that investment case, campus study, report and every ordinary study describe it.

**Why:** The run works on a private copy and stores a result (#3351). The page's draft has a button "Use this design", but no issue builds it. Without it the project keeps its old plan, and all other pages describe another design than the result.

## Conditions

1. Asks first, and lists every unit it will add with size, purchase year and price, and what it replaces. One undo step brings everything back.
2. **The units go in as the search counted them:** whole units, one row each (never one row of 36.67 MW, E4-56), with failure data, price, life and their sources.
3. Candidates of the old plan that the design does not use are set to 0 for the solve, not deleted, and listed.
4. Only from a result that is "current". "Out of date": refused, with what changed.
5. "Not decided" and "Not validated" designs may be taken. The words stay with them.
6. **Afterwards nothing reads as done that wasn't run on the project itself.** The stored result stays readable and says "taken into the project on ...". The study chain's stages are marked only by their own studies (chain issue 78).
7. A new ordinary solve then gives the same dispatch cost as the design's (relative 1e-6), and the reliability study the same hours within its own range.
8. What the project cannot hold yet is named and not dropped: a board in two sections (37), a second fuel store (38), a sea cable (44).

## Tests, each with a mutant that fails it

- Take, solve, simulate on the data centre: cost and hours as condition 7. Mutant: four units written as one row.
- Take and undo: the project is byte-identical to before.
- A change of the load between run and click: refused.
- Staged: units bought in 2030 have no effect in 2027.

## Templates (ALL-TEMPLATES-1)

Works wherever the run gives a design; otherwise "missing" with the issue that opens the run there (39 to 41).
