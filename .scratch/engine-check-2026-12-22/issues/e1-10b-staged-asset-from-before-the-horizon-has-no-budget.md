<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-10b (B): on a staged project no budget covers an asset whose build year is not an investment period

Status: needs-triage
Area: E1 investment budget
Found in: E1-10
Gated: GK A

A staged project's budget covers the assets whose build year is the budget's year. An extendable asset with a build year before the first period, or between two periods, is sized by the solve and runs in the periods its life reaches, but no budget counts what it costs.

By hand: periods 2030 and 2035, a budget of 4 MEUR for 2030, a candidate at 1 MEUR/MW, a load of 10 MW. Build year 2030: 4 MW are built. Build year 2028: 10 MW, 10 MEUR.

Since E1-10 the check names such assets ("No investment budget covers these assets: …"), so the gap is visible, but the plan can still spend more than the budget.

**Question for the fix.** Which budget should pay: the first period the asset runs in (its cost falls there in the objective), or none, with the asset refused until its build year is a period?

**Test.** The case above builds 4 MW, or is refused by name; an asset with a build year in a period is unchanged; a stored plan that spent more reads out of date.
