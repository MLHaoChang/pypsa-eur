<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-14 (B): with a connection fee, the import-cap lever still leaves a fixed link's own annual cost out

Status: needs-triage

**What is wrong.** A firm agreement with a connection fee makes a fixed link extendable inside the solve, after `services/adequacy/levers.py` `apply_lever_scenario("import_cap")` set its `p_nom` to the cap. PyPSA takes the annual cost of the entered `p_nom` off the objective, so a capital cost entered on the link is taken off at the cap, and each cap is compared on a different basis.

**Numbers.** Link entered at 100 MW, 50,000 EUR/MW a year, fee 5,000 EUR/MW a year, network of E8-11, EUR a year:

| | 0 MW | 40 MW | 80 MW |
|---|---|---|---|
| fixed link, today | 73,840,000 | 68,528,000 | 58,216,000 |
| counted right | 73,840,000 | 65,528,000 | 57,216,000 |

E8-11 did not change these figures; it is the exception to its condition 6 (one cost basis for every cap).

**Possible fix.** Cap `p_nom_max` for a link the agreement makes extendable, as E8-11 does for a link the solve sizes, and keep `p_nom` as entered.
