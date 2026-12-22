<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-27 (C): no joint optimisation when the library lacks one item, also on a shipped template

Status: needs-triage

**What is wrong.** When one need has no candidate in the library, the least-cost run marks it "unresolved" and buys the rest. The joint optimisation stops with an error, "cable GRID_IMPORT: no candidate in the library", and gives nothing.

**Where.** The shipped wind-and-solar plant template (`eh_ipp_hybrid`): its 110 kV grid cable needs a new section and the shipped library has no 110 kV cable. The least-cost run gives 247,417 EUR/a of switchgear and one unmet need.

**Fix.** Two parts: hold the need without a candidate as it is and optimise the others, naming it as unmet; and add 110 kV cables to the shipped library, or say on the template that this need stays open.
