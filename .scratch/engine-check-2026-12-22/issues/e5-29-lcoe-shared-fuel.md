<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-29 The LCOE leaves out added fuel from a shared bus and counts fuel as generation

Status: needs-triage
Suggested rank: A
Found by: GK A2 in the review of #3248; both faults were there before it

1. When a bought set takes fuel from a fuel bus that an existing set also uses, the LCOE leaves out the added fuel (solved case: 700,800 EUR a year missing).
2. The fuel supply's MWh count as if they were generation.

Both make the LCOE too low. Details in GK A2's verdict on #3248. GK finance decides the rank and measures the templates.

**Done when:** a hand case for each, and the LCOE of the nine templates before and after.
