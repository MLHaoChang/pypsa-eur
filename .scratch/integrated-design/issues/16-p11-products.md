<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 P11: goals of a product or export

Status: needs-info; plan accepted, waits for 03, 05 and the gatekeepers
Size: L, plan is `site-types.md`
Review: GK A2
Blocked by: 03, 05

**Goal:** Lost hydrogen, ammonia, concentrate and export in the simulation, with stores and tanks.

**Files:** `services/adequacy/product_reliability.py` (new).

## Conditions

1. Plan: `site-types.md` on `claude/integrated-site-types`; changes in `../p11-review.md`.
2. The dispatch does not know an outage in advance.
3. Bought-in product does not count as delivered.
4. Import and export of one connection fail together.
5. Every unit has its own random stream. The prototype shares one, and a second connection then looked worse (`../spec.md`).
6. Minimum load, start-up and downtime of process units; stores start from a run-in year.

## Tests, each with a mutant that fails it

- **First:** on a site with electricity only, the same draws give the same short hours as `mc.py`.
- One electrolyser and one store by hand.
- No store, and a store larger than any outage.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | does not apply: no product |
| Data centre, staged | does not apply: no product |
| Microgrid | does not apply: no product |
| Microgrid, staged | does not apply: no product |
| Hybrid plant | export |
| Hydrogen | hydrogen |
| Hydrogen, staged | hydrogen, per period |
| Ammonia, staged | ammonia, per period |
| Concentrator, staged | concentrate, per period |
