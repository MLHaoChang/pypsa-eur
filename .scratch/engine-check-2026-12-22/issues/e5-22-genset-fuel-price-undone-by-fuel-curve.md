<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-22 · The study's "Genset fuel price" does nothing for a genset with a fuel curve

Status: done (#3159); merged 2026-12-25, checked against master 2026-12-30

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

## Answer: every factor checked by solving

| Factor | Before | Now |
|---|---|---|
| Map: genset fuel price, fuel curve | no effect | as a typed fuel price |
| Map: genset fuel price, genset as a link | moved the link's own cost too, and only that cost when the fuel bus also feeds something else | moves the fuel supply's price, once |
| Map: PV, battery, genset capital cost, upfront cost beside a yearly cost | no effect | moves |
| Map: the same, upfront cost alone | refused as "zero" | moves |
| Map: battery capital cost, priced parts | no effect | moves; the upkeep stays |
| Map: grid price, solar, wind, load | moves | unchanged |
| Investment case: PPA price of zero | shown as no effect | refused with the reason |
| Investment case: capex, opex | moves (opex since #3131) | unchanged |
| Chat sweep: yearly cost beside an upfront cost | accepted, no effect | refused with the reason |
| Chat sweep: marginal cost with a fuel curve | refused with the reason | unchanged |

Open, read in the code and not yet measured: "Grid energy price" multiplies the price on the grid asset only. A price that a tariff adds at the solve would not move, and the map does not say so.
