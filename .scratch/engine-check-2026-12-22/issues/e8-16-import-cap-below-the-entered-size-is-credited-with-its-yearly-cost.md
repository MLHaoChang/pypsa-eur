<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-16: an import cap below the entered size reads as saving the yearly cost of the difference

Status: needs-triage

**What is wrong.** In the import-cap comparison, a connection the solve sizes may be entered with a size. A cap below that size is credited with the yearly cost of the difference. If the connection already stands, that money is spent and nothing is saved.

**Numbers.** 60 MW entered, cap 40 MW, 50,000 EUR per MW and year: the row's cost is 1,000,000 EUR a year lower for the 20 MW.

**Possible fix.** The row says so, for example that the saving only holds if the 20 MW are not built yet. The app does not know whether an entered size stands already or is only a start value (`apply_lever_scenario` in `services/adequacy/levers.py`).

Found by GK finance (3) in the review of #3099, 22 December 2026; not needed for that merge.
