<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 38 An element beside a capped block claims a lowest cut-set order of ">3"

Status: done (#3505)
Numbered 28 on `claude/staged-fmeca-per-period`; that number is taken on master.
Size: S
Review: GK A and second pass; UX only if a new wording appears
Source: two-axis review of issue 04 slice 2, 2026-12-22; reproduced on the branch, in code unchanged from master

## What

When a block is too wide to search in full, the FMECA marks the elements inside it "not established". Elements beside it can form cut sets with those inside, and they are not marked.

Example: `Parallel(x, 299-of-300)`. The smallest cut set that holds `x` is `x` with any two of the 300 units, so its lowest order is 3. The payload says `capped: true` and gives `x` the order `">3"`, which reads as "in no cut of 3 failures or fewer". The units inside correctly read "not established".

Single points of failure are not affected: a capped search finds every one.

## Fix and acceptance

`fmeca_table` takes the elements in doubt from `_names_under(root, t.capped, ...)`, which only goes down from a capped block. In a capped search, any element without a cut set found could be in one that was missed.

- [x] In the example, `x` does not read `">3"`: it reads 3
- [x] An order found by the search still shows, unless a smaller one may have been missed: every order is exact now
- Does not apply: `tests/fixtures/flat_fmeca_pins.json` never reached master. The comparison of whole tables with master (GK condition 1 below) takes its place.

## Files

`pypsa-gui/backend/services/adequacy/fmeca.py` (`_names_under`, `fmeca_table`), `pypsa-gui/backend/tests/test_adequacy_fmeca.py`

## Comments

**2026-12-22 · GK A2 (6): a separate PR, directly after issue 04 slice 2, with these conditions.**

1. In a capped search it is not only ">3" that can be wrong. An order that was found, 2 or higher, is only an upper limit, because a smaller set may be among the combinations not visited. Check both beside and inside the capped block. Such a row reads "not established", or "3 or fewer" to keep what was found. Order 1 stays exact.
2. The `effect` text says the same as the order. Today it says "no cut of 3 failures or fewer", and "one more failure cuts supply" for a found order.
3. A row stays exact only where the cap provably can't touch it. If that can't be shown simply, mark every row of order 2 or higher in a capped payload.
4. Test against brute force on small diagrams with the cap lowered: `x` beside the capped block, `x` inside it, two capped blocks, a standby, a common-cause group. Mutant: the marking limited to elements inside the block again.
5. A stored capped payload from before the fix reads its orders of 2 and higher as not established in the panel, xlsx, report and chat; one that is not capped stays as it is. If no stored payload can reach a reader, show that instead.
6. Uncapped payloads stay byte-equal to master.

**2026-12-22 · GK A2 (7), replacing GK A2 (6): plan the exact search first.** Under the owner's accuracy rule, as GK relays it, the stop at 20,000 combinations is not a reason by itself. The plan goes to GK before the code and gives the exact search's measured time and memory on the shipped templates and on one large case. "Not established" is only for cases beyond a limit that was measured, and the result names that limit.

For that plan, from the review of issue 04 slice 2 (not measured on a shipped template): `MAX_COMBINATIONS` bounds the child combinations walked, not `_product` or `_minimise`. Three parallel strings of 40 units took 68 s with `capped` False; a 47-of-49 block took 6 s. The FMECA repeats the search once per investment period, inside the route's locked read.

**2026-12-29 · Plan for GK A2, before any product code.** Measurements: `../cut-orders/`. The prototype is in the history of this branch (adc61de2).

*Finding.* No cap is needed. The table needs each element's lowest cut order, not the list of cut sets. An element's lowest order is one plus the fewest other failures that leave the supply up without the element's failure and down with it. That can be computed block by block. With shared shocks it is done once for every choice of up to two other shocks.

*Checked.* The prototype equals brute force on 45,965 random diagrams in two runs (28,179 before the pair step was vectorised, 17,786 after). They have up to 22 elements, with series, parallel, count and capacity blocks, standby units and up to three overlapping groups. Where master's walk is not capped, its orders equal brute force too.

*Measured, orders only* (`measured.txt`, `avail.py`):

| Case | Exact | Master now |
|---|---|---|
| Every template diagram, with and without a group of its generators | at most 0.003 s | the same orders, never capped |
| 298-of-300 | 0.014 s | capped |
| 3 parallel strings of 40 | 0.004 s | 54 s |
| 47-of-49 | 0.001 s | 6 s |
| 300 units in 4 sizes, 8 groups | 0.041 s | not run |
| 300 units, all of different size | 0.8 s, 21 MB | not run |

`eh_h2_hub_staged` and `eh_ipp_hybrid` have no diagram, so they are not in the table.

*Change*, all in `fmeca.py`:
1. `fmeca_table` takes its orders from the new function. `cut_sets` stays for its tests, or goes if nothing else needs it.
2. No row reads "not established" for its order, and `capped` is always False. The key stays in the payload.
3. `truncated` keeps master's value on every diagram that is not capped today, so those payloads stay byte-equal. It is computed from the largest cut size of each block instead of the walk.
4. The tests that pin a capped row as "not established" change to the exact order. That makes them stricter: 58-of-60 gives 3, the three 10 MW units give 3.

*Tests.* `x` beside `299-of-300` gives 3, which fails on master. Brute force on small seeded diagrams: beside and inside a wide block, two wide blocks, a standby, a common-cause group. Old and new payloads byte-equal on the templates and on random uncapped diagrams. A time guard on the three strings of 40.

*Questions for GK.*
- (a) `max_order` above 3 is only used by tests. The pair step covers order 3. Recommended: refuse a higher order in the new function, since no caller asks for one.
- (b) A capacity block wider than 12 units always sets `truncated` on master, even with no larger cut. Recommended: leave it, for byte-equal payloads.
- (c) Found while measuring, not part of this issue: with the cut search out of the way, the availability figures become the limit. 298-of-300 takes 12 s, 20 units of different size 13 to 15 s, and 300 units in 4 sizes did not finish in 60 s. Recommended: a separate issue.

Still to show in the PR (condition 5): whether a stored capped payload can reach a reader.

**2026-12-29 · Related issues.** Issue 27 of `claude/staged-fmeca-per-period` (Guided does not say that the search was cut short) is not carried over: with this plan no search is cut short. If GK refuses the plan, it needs its own number here. Its issue 26 (assumptions refused while another read runs) is not carried over either: `study_chain.quiet_read` on master now waits up to 1 s for the lock.

**2026-12-29 · GK A2 (14): GO, built.** GK checked the prototype with its own calculation from the definition: 8,897 diagrams, every order equal. Its conditions:

1. `truncated` equals master's: 62,966 random diagrams that master did not cap, with standby units and up to three overlapping groups, give the same whole table. The comparison found one difference on the way, a wide pool that is short from the start; it has its own test.
2. The `effect` text follows the exact order; tested on two banks that were capped.
3. `_reach` says why pairs are enough and refuses a larger budget.
4. 1,000 units of different size: 4.5 s, about 220 MB. The pairs are gone through one row at a time.
5. The brute-force test is in the suite (320 random diagrams with fixed seeds), with mutants for each of the three states.
6. No stored payload reaches a reader: the page, both workbooks, the chat tool and the report's chapters each calculate it when asked. Report files made before the fix keep what they said.

`cut_sets`, `minimal_cut_sets` and the capped search are gone, since only tests used them. Issue 42 holds the availability figures.
