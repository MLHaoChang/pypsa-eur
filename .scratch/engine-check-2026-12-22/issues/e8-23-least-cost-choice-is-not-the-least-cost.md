<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-23 (A): "at least cost" is up to 85 % dearer than the cheapest design, and "the library could not meet" is not always true

Status: needs-triage

**What is wrong.** The least-cost run picks the cheapest candidate for each need on its own, and sizes the capacitor bank for the transformer that stands there today, not for the one it buys. The module text says so. The page does not: it reads "what the study buys, at least cost" and "N needs the library could not meet". When the joint optimisation has not been run, these costs go into the investment case.

**Numbers** (`harness/e8_campus_joint.py`, random campuses with one transformer group and one bank type; every combination solved directly in pandapower). Of 125 campuses for which a design exists:

- 49 are dearer than the cheapest design, by up to 181 %;
- 22 read "could not meet", although a design exists. The joint optimisation finds one in all 22.

The dearest: 41.1 MW, band 31.6 Mvar: 3 x 50 MVA + 2 banks at 253,316 EUR/a, against 1 x 63 MVA + 1 bank at 90,300 EUR/a. Three more:

| Campus | Least-cost run | Cheapest design that passes |
|---|---|---|
| 39.0 MW, band 29.24 Mvar | 3 x 50 MVA + 2 banks, 314,098 EUR/a | 3 x 31.5 MVA, no bank, 172,471 EUR/a |
| 33.4 MW, band 19.99 Mvar | 3 x 40 MVA + 2 banks, 191,106 EUR/a | 1 x 50 MVA + 2 banks, 103,300 EUR/a |
| 21.6 MW, band 4.95 Mvar | bank "not met": the library stops at 12 Mvar, 12.2 asked | 1 x 31.5 MVA + 3 banks, 3.31 Mvar, 70,782 EUR/a |

Two routes: the direct enumeration and the engine's own joint optimisation give the same cost to the euro in all four.

**A second point inside it.** The least-cost run asks the banks for the gap plus the 20 % margin; the joint optimisation asks them only to reach the band. That is why the last campus fails one and passes the other. The owner has to say which rule holds.

**Lines at fault.** `gridspine/static/campus_invest.py` `_needs` (the gap of the campus as described) and `pages/CampusInvestmentSection.tsx` (the two texts).

**Fix.** At the least the words: "chosen need by need" and "not met by this method", with a pointer to the joint optimisation. Better: size the bank after the transformer choice.
