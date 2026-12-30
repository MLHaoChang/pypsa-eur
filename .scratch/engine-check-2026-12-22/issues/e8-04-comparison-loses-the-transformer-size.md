<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-04 (B): the comparison's transformer column is empty unless the link is called "transformer"

Status: done (#3096); merged 2026-12-22, checked against master 2026-12-30

**What is wrong.** The loop writes the library size under the grid link's own name; the comparison reads it under the fixed key `transformer`, so the size is lost.

**Reproduction.** By reading, both ends: `sizing_loop_runner._transformer` writes `library={inp.link: up}`; `intent_table.build_row` reads `library.get("transformer")`. For link `trafo` the loop returns `library = {"trafo": 125.0}` and the column has no value.

**Who sees it.** The transformer column in `IntentComparisonSection.tsx`. No reason is given for the gap.

**Fix.** Pass the link name to `build_row`, or have the loop return the size under a fixed key as well. Test: a row built from a real loop result with a link of another name shows the size.

## Comments

Built: `build_row` takes the link's name; an existing transformer's rating fills the column too.

The gatekeeper's GO on the plan (22 December 2026) set these conditions:

- **C1** Built link: p_nom, limits and extendable stay as entered in every round. Check the need against its own rating before the library. The result says it is existing, was not resized, and the typed sizes were not used.
