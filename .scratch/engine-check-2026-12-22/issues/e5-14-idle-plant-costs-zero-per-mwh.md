<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-14 · A · A plant that is paid for but never runs shows a cost of 0 EUR/MWh

Status: needs-triage

**Wrong.** In the scenario comparison and the workbook a carrier that costs money and produces nothing reads 0.00 EUR/MWh, so standby plant looks like the cheapest source. A cost per MWh does not exist there; the right entry is "not available".

`services/compare/economics.py:709` `_lcoe` returns `0.0` when there is no output. Readers: `CompareView.tsx:1862` and `services/results_workbook/scenarios.py:464`.

**Reproduce.** `e5-scripts/unused.py`: a 5 MW standby plant at 100 000 EUR/MW a year gives capex 0.5 m EUR, 0 GWh, LCOE 0.0.

**Routes.** (1) By hand: 500 000 EUR / 0 MWh has no value. (2) The asset table, for the same quantity, leaves it empty (`services/results/asset_economics.py`).

**Fix, for the builder.** Return None and let the readers show "not available"; the comparison already does this when prices are missing. `CompareView.tsx:1594-1659` works the figure out again on the screen and needs the same rule.
