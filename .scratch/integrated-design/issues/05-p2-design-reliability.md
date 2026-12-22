<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 P2: reliability of one design

Status: needs-info; waits for 01, 02, 04
Size: M
Review: GK A2
Blocked by: 01, 02 (G4), 04

**Goal:** One function gives every reliability index of a design with its range and causes.

**Files:** `services/adequacy/design_reliability.py` (new), `mc.py`.

## Conditions

1. Common causes and maintenance windows are inside. Until then they hold a goal back.
2. A battery fails as a unit; today its failure rate only shrinks its power.
3. Every unit has its own random stream, by name. A new unit never changes another unit's outages.
4. Causes: each hour once, combinations on their own line.
5. The range uses a fixed number of looks; the chosen set is confirmed on fresh draws.
6. A formula value and a sampled value stay apart until the last sum.
7. Standby generators can fail to start on demand, with a probability and its source (V4). Without data: named, figures too good.
8. Stores do not start every week full: weeks in sequence, or a run-in (V5). Measure the difference.
9. Looks, range and exact shares as in issue 01, condition 5.
10. **A shared on-site fuel store (GK A2 (14))** is a common cause of the generators that run from it, by `bop.fuel_kind`; a gas line is a case of its own. The result says whether the generators' own failure data already hold fuel failures, and whether an entered common-cause group holds the same generators: never counted twice. `mc.py` allows a unit in one common-cause event only, so a generator in an entered group and on a fuel store needs a rule. Built first in the microgrid slice (17), used here.
11. Where an assumed value alone decides between reached and not decided, the result names it.

## Tests, each with a mutant that fails it

- Adding a unit that delivers nothing changes no figure, bit for bit.
- Two units with a common cause against the exact value.
- The full chain with one failing battery against the exact chain.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | works |
| Data centre, staged | works, per period |
| Microgrid | works |
| Microgrid, staged | works, per period |
| Hybrid plant | electricity only; product with 16 |
| Hydrogen | electricity only; product with 16 |
| Hydrogen, staged | electricity only; product with 16 |
| Ammonia, staged | electricity only; product with 16 |
| Concentrator, staged | works for load |
