<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-04 · D · A battery's grid charging bill falls when the wind and solar plants age

Status: needs-triage

In `eh_ipp_hybrid` the only imports are the battery's own charging: 19 592 EUR of network charges in year 1. The pair `bill_degradation` / `bill_degradation_base` (`services/results/finance_case.py` `_c5_pair`) treats that bill as if the wind and solar output had caused it, so the bill shrinks as they age. With less wind and solar the battery would buy the same or more from the grid, not less.

Size: 6 457 EUR of project NPV (12 888 499 shown, 12 882 042 without the pair); the IRR moves by less than 0.01 percentage points. The case already carries the flag `degradation_bill_value_negative:_`.

This pair is the only difference between the engine's cash and an independent rebuild of the case (`e5-scripts/rebuild_ipp.py`).

**Fix, for the builder.** No pair when the avoided bill is negative, that is when the site has no load that the generation serves.
