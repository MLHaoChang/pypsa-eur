<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-18 · D · Two unstated rules for investment lines typed in the business case

Status: needs-triage

The amounts are right by hand (`e5-scripts/bc.py`). Two rules are not told to the user:

1. "Refresh every N years" is paid N years after the purchase: bought in 2030 with N = 6, paid in 2036 and 2042. The investment case pays for a worn-out part in its last year of service, here 2035 and 2041. The same battery entered both ways differs by one year of discounting.
2. The case's contingency is added to a typed line. 1 000 000 EUR in 2025 money becomes 1 104 081 EUR in 2030 by price growth, and any contingency comes on top, although a typed price may already include it.

**Fix, for the builder.** Use the investment case's timing for both, and say on the line that contingency is added.
