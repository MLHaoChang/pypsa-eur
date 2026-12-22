<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-04 (B): the comparison's transformer column is empty unless the link is called "transformer"

Status: needs-triage

**What is wrong.** The loop writes the library size under the grid link's own name; the comparison reads it under the fixed key `transformer`, so the size is lost.

**Reproduction.** By reading, both ends: `sizing_loop_runner._transformer` writes `library={inp.link: up}`; `intent_table.build_row` reads `library.get("transformer")`. For link `trafo` the loop returns `library = {"trafo": 125.0}` and the column has no value.

**Who sees it.** The transformer column in `IntentComparisonSection.tsx`. No reason is given for the gap.

**Fix.** Pass the link name to `build_row`, or have the loop return the size under a fixed key as well. Test: a row built from a real loop result with a link of another name shows the size.
