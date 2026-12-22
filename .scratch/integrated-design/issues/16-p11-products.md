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
4. Bought-in product is shown beside it with its cost.
5. Import and export of one connection have one failure history, from the link field `physical_connection` (issue 24), not from a name.
6. Minimum load, start-up and downtime of process units are in before the first figure is shown; stores start from a run-in year.
7. Outages come from `mc.py`'s own chains and streams, one per unit, common causes included. Never rounded outwards.
8. The load or product is served as early as possible; a loss is never placed while a store could still serve it. Fixed before any hours or events are shown.
9. Plans again at every outage change and every 24 h; window and interval are chosen by a measured test (24, 48, 96, 168 h). The figure must not depend on the window. The result says that weather and demand inside it are taken as known.
10. Each product has the time over which a shortfall may be made up with its source. LATE-DELIVERY-1 (owner): a missed delivery counts as delivered if real spare production makes it up in time; input, default 30 days from the missed delivery.
11. The goal is judged on the mean delivered share with its range; the worst years stand beside it.
12. Which load goes first when not all can be served is an input with a source.
13. "Not decided" while the main producers have no failure data.
14. Every figure per year and per period, weights as in `mc.py`.

## Tests, each with a mutant that fails it

- **First:** on a site with electricity only, the same draws give the same short hours as `mc.py`, with one store or none. With several stores the two rules differ rightly; state the difference and which is the certificate's.
- One electrolyser and one store by hand.
- 1.00 % unavailability is drawn as 1.00 %.
- A second connection that is never needed changes no draw.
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

## Second pass: NOT OK

T1 to T8 in `.scratch/handoffs-2026-12-22/site-types-second-pass.md` on `claude/coordinator-v104-1797911074` @72b5dcf3ef99f2e657c6685d6295696eb878d223, not yet worked in here. The prototype's product figures are not valid until T1 is fixed. T4 (reference of the hybrid plant) also concerns `../packages.md`.
