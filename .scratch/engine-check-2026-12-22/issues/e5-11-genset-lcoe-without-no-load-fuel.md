<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-11 · A · A genset's cost per MWh leaves out no-load fuel, running-hour maintenance and starts

Status: needs-triage

**Wrong.** The comparison's economics tab and the asset table work out running cost as output × `marginal_cost` (`services/compare/economics.py:55` `vom_t`; `services/results/asset_economics.py:393`). With a fuel curve, the no-load fuel and the cost per running hour sit in `stand_by_cost`, and starts in `start_up_cost`. Neither place reads them.

One 6 MW genset with a fuel curve (`e5-scripts/carrier.py`, 21 170 MWh a year):

| | Running cost, EUR/yr | EUR/MWh |
|---|---|---|
| comparison, by carrier | 4 064 640 | **192.0** |
| asset table | 4 064 640 | **192.0** |
| cost breakdown (starts not weighted, E5-06) | 4 695 560 | - |
| solver's objective, and by hand | 4 768 360 | **225.2** |

**Routes.** By hand: fuel 2.4 × 80 per MWh, no-load fuel 0.2 × 6 MW × 80 per hour, 12 EUR per hour, 2 starts × 100 × 365. The solver's objective gives the same total. The asset table's own text says its sum equals the cost breakdown "EXACTLY" (asset_economics.py:107); here it does not.

**Who sees it.** Anyone comparing a genset with a fuel curve, or any unit with start or stand-by costs: it looks 15 % cheaper than it is. No template checked sets these.

**Fix, for the builder.** Add stand-by cost × status and weighted start and stop costs to both places, from one shared function; test that the asset sum equals the cost breakdown and the objective.
