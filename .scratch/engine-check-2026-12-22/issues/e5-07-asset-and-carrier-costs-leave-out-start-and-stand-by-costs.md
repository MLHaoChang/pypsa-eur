<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-07 · Asset economics and the carrier comparison leave out start-up, shut-down and stand-by costs

Status: needs-triage

Found while fixing E5-06.

**Wrong.** `services/results/asset_economics.py` and `services/compare/economics.py` (with `services/compare/dispatch.py`) work out an asset's running cost as output × marginal cost. Start-up, shut-down and stand-by costs are in no figure there: not in `vom_cost_eur`, the net profit, the LCOE or the carrier's `opex_meur`. A generator with a fuel curve pays its no-load fuel and its O&M per running hour as a stand-by cost, so that part is missing too.

**Measured.** The genset of `tests/test_start_cost_readers.py::_day` (one day standing for a year, two starts of 100 EUR): `cost_breakdown.opex` 1,022,000 EUR, `vom_cost_eur` 949,000 EUR. The 73,000 EUR of starts is missing. The docstring of `compute_asset_economics` says the two are equal "EXACTLY"; that holds only without these costs.

**Who sees it.** Results → Economics per asset, the carrier table and Compare, for any project with committable units that have such costs.

**Fix, for the builder.** Take each asset's operating cost from `periodized_costs.statistics_view(n).statistics.opex(groupby=False)`, as `value_flows._asset_costs` does, or add the three costs by hand; then test the "EXACTLY" on a network with all three.
