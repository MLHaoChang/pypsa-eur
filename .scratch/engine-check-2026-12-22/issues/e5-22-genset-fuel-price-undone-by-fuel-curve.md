<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-22 · The study's "Genset fuel price" does nothing for a genset with a fuel curve

Status: needs-triage

Found by the finance review of PR #3131 (the same fault as E5-05, in another place).

**Wrong.** The study variable "Genset fuel price" (`services/study/system_type_map.py`, `genset_fuel_price`, applied by `apply_variable`) scales `marginal_cost` only. For a genset with a fuel curve, the solve calculates `marginal_cost` again from `fuel_price`, so the step has no effect.

**Measured.** One 6 MW genset with a fuel curve (2.4 MWh fuel per MWh, no-load 0.2, fuel 80 EUR/MWh, 12 EUR per hour on, 100 EUR per start), one day standing for a year:

| | Objective, EUR/yr |
|---|---|
| base | 4,768,360 |
| "Genset fuel price" × 1.2 | 4,768,360 |
| `fuel_price` × 1.2, by typing it | 5,693,416 |

By hand: the fuel is 4,064,640 for the energy and 560,640 without load; with 20 % more it is 5,550,336. Add 70,080 for the hours on and 73,000 for the starts: 5,693,416.

**Who sees it.** A tornado or a two-variable sweep over the genset fuel price, for a site whose genset has a fuel curve: its bar is zero.

**Fix, for the builder.** Scale `fuel_price` where `fuel_curve.owned(row)` derives the marginal cost, as `ic_sensitivity.opex_step` does since #3131. The variable is a price, so the O&M cost per running hour stays. Test by solving, with the figures above.
