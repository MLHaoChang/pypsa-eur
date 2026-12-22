<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 28 An element beside a capped block claims a lowest cut-set order of ">3"

Status: ready-for-agent
Size: S
Review: GK A and second pass; UX only if a new wording appears
Source: two-axis review of issue 04 slice 2, 2026-12-22; reproduced on the branch, in code unchanged from master

## What

When a block is too wide to search in full, the FMECA marks the elements inside it "not established". Elements beside it can form cut sets with those inside, and they are not marked.

Example: `Parallel(x, 299-of-300)`. The smallest cut set that holds `x` is `x` with any two of the 300 units, so its lowest order is 3. The payload says `capped: true` and gives `x` the order `">3"`, which reads as "in no cut of 3 failures or fewer". The units inside correctly read "not established".

Single points of failure are not affected: a capped search finds every one.

## Fix and acceptance

`fmeca_table` takes the elements in doubt from `_names_under(root, t.capped, ...)`, which only goes down from a capped block. In a capped search, any element without a cut set found could be in one that was missed.

- [ ] In the example, `x` does not read `">3"`
- [ ] An order found by the search still shows, unless a smaller one may have been missed
- [ ] The capped case in `tests/fixtures/flat_fmeca_pins.json` moves only where this changes a row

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
