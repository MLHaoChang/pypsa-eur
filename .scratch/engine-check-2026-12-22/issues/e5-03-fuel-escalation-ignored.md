<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-03 · A · The "fuel" price growth never reaches the fuel of a generator

Status: needs-triage

**Wrong.** A generator's running cost is one line, stream `vom`, which grows with the `opex` rate (`services/commercial/participants.py:676-679`, `services/finance/cashflow.py` `STREAM_CLASS`). Only a fuel-supply generator on a fuel bus gets the `fuel` stream. So a user who types a fuel price growth sees no change, and no message says so.

| `eh_microgrid`, as shipped apart from the rate | Project NPV, EUR | IRR |
|---|---|---|
| fuel 2 %, other costs 2 % (shipped) | 1 653 691 | 10.34 % |
| fuel 5 % | **1 653 691** | 10.34 % |
| fuel 0 % | 1 653 691 | 10.34 % |
| the running-cost line at 5 % (`opex` 5 %, which also moves 5 kEUR a year of fixed O&M) | 3 374 822 | 13.05 % |

The diesel units' running cost is all fuel (260 EUR/MWh), 2.75 MEUR in the first year. Leaving the `fuel` rate out of the inputs altogether is accepted too, although the spec makes a class with cash and no rate "not established" (plan P4, C4).

As shipped, every rate is 2 %, so no shipped figure is wrong. The figure is wrong once the user types another fuel rate.

**Routes.** The line's class read in the code and in the built case (`vom`, class `opex`); the four runs above (`e5-scripts/fuel.py`).

**Fix, for the builder.** Split the running cost where the split is known (a fuel curve states slope, no-load fuel and price). Where only `marginal_cost` is given, see the choice.

**Owner's choice.** How should a generator's single running cost grow when it burns fuel?

1. (Recommended) With the fuel rate for a carrier that burns fuel, and say so beside the line.
2. Ask the user for the fuel share of the running cost, with 100 % suggested.
3. Keep the operating-cost rate and say next to the fuel rate that this case has no fuel line.

**Shipped templates (checked on all nine, `e5-scripts/affected.py`).** No figure changes. Fuel and operating costs both grow 2 % a year in every one, so the missing fuel rate makes no difference until a user changes it.
