<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-17 · D · Yearly payments come out 0.27 % low or high in a leap year

Status: needs-triage

- A lease, a demand-response availability payment and a fixed service fee pay hours represented / 8784 when the modelled year is a leap year (`services/commercial/contracts.py:329`). With the usual 8760 hours a lease of 1 000 000 EUR a year settles at 997 268 EUR for 2028 and 1 000 000 EUR for 2030 (`e5-scripts/cod.py`).
- The yearly capacity fee in a tariff divides by 8760 in every year (`services/commercial/tariff_engine.py:585`), so 8784 hours are charged 0.27 % too much. The bill discloses this in a note.

A yearly amount is one amount. The two rules also disagree with each other.

**Fix, for the builder.** One shared rule: a full modelled year, 8760 or 8784 hours, counts as 1.
