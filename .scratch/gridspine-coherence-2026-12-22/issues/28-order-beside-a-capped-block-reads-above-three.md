<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 28 An element beside a capped block claims a lowest cut-set order of ">3"

Status: needs-triage
Size: S
Review: GK A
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
