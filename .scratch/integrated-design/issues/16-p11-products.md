<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 P11: goals of a product or export

Status: part 1 under way (state of each slice: `.scratch/integrated-design/p11-part1-state.md`, plan: `p11-part1-plan.md` beside it, both on `claude/product-reliability`); part 2 waits for 03 and 05
Next slice for a fresh builder: the concentrator, `.scratch/integrated-design/p11-part1-concentrator.md` on `claude/product-reliability` @43be114c53; starts when #3500 is on master and GK A2 has agreed to its one new rule
Size: L, plan is `site-types.md`
Review: GK A2
Blocked by: part 1: #3111, #3136, #3211 on master, #3120 for the hybrid plant. Part 2: 03, 05

**Goal:** Lost hydrogen, ammonia, concentrate and export in the simulation, with stores and tanks.

**Files:** `services/adequacy/product_reliability.py` (new).

## Parts (planning lead, 23 December)

The certificate simulates only the electricity supply today: crusher, mills, flotation, stockpile, electrolyser, ammonia synthesis and hydrogen store are not in it, so their failures change no verdict (`.scratch/assumed-ranges/template-table.md` on `claude/assumed-range-templates`). This issue is the package that brings them in.

1. **Engine, can start before the goal exists:** delivered share per product and period on one design, with its range, from `product_reliability.py`. Shown nowhere yet. First the hydrogen hub, then ammonia, concentrator, hybrid plant.
   - **Reused:** `mc.py`'s outage chains, streams and common causes (one stream per unit, by name); #3136 for outages too rare to be drawn; `resolve_outage_params`; #3211's `assumed_ranges.bracket` with the ranges per machine, `failing_helps` true for a machine that uses power when the goal is on electricity; `process_uc` for minimum load and start-up; `physical_connection` (#3120).
   - **New:** the machines as units that can fail; the hourly dispatch with product buses, stores and tanks across outages (prototype `repro/product_outage.py` on `claude/integrated-site-types`, with both faults of T1 and T5 corrected); the make-up account.
   - **Not reused for the goal:** `process_loss.py`, which turns one outage of a link into lost tonnes without a new dispatch and without combinations. On one outage with a hand-made case both give the same tonnes, or the PR says why not.
   - Machines on one line stop each other through the product balance, not by a rule of their own. A park of ten or more turbines or inverters loses its average share (same table).
   - The ammonia tank has no high value: "not decided" where its outage counts. Measured first: time of one design with minimum load (T7).
2. **Goal, search and page:** the product goal through 03, 05 and 08.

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
10. Each product has the time over which a shortfall may be made up with its source. LATE-DELIVERY-1 (owner): a missed delivery counts as delivered if real spare production makes it up in time; input, default 30 days from the missed delivery. The capacity of the delivery connection is an input per product; while it is empty, both shares are given and the goal is reached only if it is reached without make-up, else "not decided: enter the capacity of the delivery connection" (GK A2, 23 December).
11. The goal is judged on the mean delivered share with its range; the worst years stand beside it.
12. Which load goes first when not all can be served is an input with a source. Not set: electricity first, products last, and the result names that order (GK A2, 23 December).
10b. The contract may grow with the periods (hydrogen 10, 18, 25 MW). One goal and one product for all periods; `Product` gets an optional contract per period, added with its first reader (generic engine, PR 1b), not in #3098. Agreed with P0 (6): `Product.contract_by_period`, period name to amount in `contract_unit`; `contract` is that of the first period; `Result` checks both and that every period is named. A contract of 0 is refused with the reason: "not judged" would leave the whole goal "not decided". A product that starts later is a change of its own.
13. "Not decided" while a unit has no failure data. With a low and a high value (issue 30, point 5): "reached" or "not reached" only if all-bad and all-good agree, with the line "rests on assumed failure data for ..."; else "not decided", naming the deciding machine or "several together".
14. Every figure per year and per period, weights as in `mc.py`.

## Tests, each with a mutant that fails it

- **First:** on a site with electricity only, the same draws give the same short hours as `mc.py`, with one store or none. With several stores: T8 below.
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

## Second pass, T1 to T8, worked in

The full text is on `claude/coordinator-v104-1797911074`, `.scratch/handoffs-2026-12-22/site-types-second-pass.md`. **Second pass (13): OK** @eb46e6e24cb07161b354ce2aa6a825c4c1c27626, for the plan only; ammonia and staged hydrogen are run again before anyone uses their figures. Where a row adds to a condition above, both hold.

| # | Finding | What holds now |
|---|---|---|
| T1 | Product was lost while the store still held some: early and late loss cost the same. Hydrogen 97.71 % as written, 98.38 % with a later loss slightly cheaper, the same at 48 h, 168 h and with every outage known | Condition 8. A later loss costs slightly less, and that changes nothing else. Tests: the same result with two sizes of that small difference; the same result with every window length; no loss in an hour in which a store could have served it. Ammonia and staged hydrogen are run again before a figure is shown |
| T2 | The goal counts the yearly amount, the prototype counted hours: 97.9 % or 100 % on the same draws | LATE-DELIVERY-1, condition 10. A missed amount carries its own deadline; later production first covers the contract of that hour, then the oldest missed amount, then the store, up to the real spare capacity of the electrolyser, the synthesis plant and the delivery connection in each hour. What is made up counts for the period in which it was missed. Whatever is open at its deadline is lost for good; what is open at the end of the modelled time gets a run-out of the make-up period. A delivery from the store during an outage is in time and never enters this account |
| T3 | A site passes because data are missing | Condition 13, for every main producer: wind, solar, synthesis, crushers, mills. "Not decided", never "reached". Data: issue 30 |
| T4 | The hybrid plant's reference moved with the design | HYBRID-GOAL-1: 97 %, assumed, changeable. The reference is the failure-free delivery of the baseline as first dimensioned, on the same weather and per period, stored with the result and the same for every design. Choosing another baseline for the comparison does not move it. Share = delivered energy / reference, so it can exceed 100 %; lost MWh stand beside it |
| T5 | Outages drawn about an hour too long at both ends: 1.13 % for 1.00 % | Condition 7: whole hours from `mc.py`'s own chains, which are not biased (second pass: 1.00 % given, 0.9995 % drawn). The prototype's rounding goes |
| T6 | 20 draws leave ± 0.6 points; columns with different draws were compared | Each figure with its range; columns, designs and "known in advance" on the same draws |
| T7 | "Fits 24 h" is not shown | Measure one design with minimum load, start-up and load flow of the outage states before anything is simplified (ACCURACY-FIRST-1) |
| T8 | "Same draws as `mc.py`" needs a rule | `mc.py` gives the certificate's figure for every load index, whatever the number of stores. The product simulation shows product and export figures only, never a second figure for the same load index. In the test: the same hours on the same draws with no store or one, the same charging rule and no minimum load. With several stores the difference is a test report; larger than the range, it is an issue before release |

**More tests, each with a mutant that fails it**

- The hybrid plant's reference is the same number for every design; a unit that delivers nothing leaves the share unchanged.
- A missed amount made up on day 29 counts, on day 31 not; make-up never exceeds the spare capacity of any hour.
- A store that bridges a whole outage: 100 %, and nothing in the make-up account.
