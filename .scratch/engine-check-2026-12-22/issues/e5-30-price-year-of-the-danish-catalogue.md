<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-30 Price year of the Danish technology catalogue: 2015 or 2020?

Status: wontfix
Rank: B proposed (if 2020 is right, engine prices from this source are about 6 % too high)
Found by: the builder of the transformer prices

The catalogue (version 17) says its prices are at 2020 level. The library's conversion to today's money treats them as 2015.

**Do:** read the price year in the catalogue itself, for the version each library row was taken from. List every row from this source, not only engines. Correct the conversion where it is wrong, with finance's review.

**Done when:** each row names the version and price year it was read from; a test converts one row by hand; the nine templates are shown before and after.

## Result, 23 December 2026

Nothing to change: the library's engine prices are right. The January 2020 edition says "fixed prices, at the 2015-level" and prints the same diesel figures as the May 2025 edition, whose text was updated and whose tables were not. The agency's own Excel, converted to 2020 prices, has 0.3615 there (0.34 x 1.0634).
