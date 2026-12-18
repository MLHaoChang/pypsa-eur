<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Store asset route weights energy differently from the assistant's store figures

Status: needs-triage
Review: GK B
Blocked by: none
Type: task
Source: AA 37 (route parity for the store energy and loss figures), declared gap

## What is left

`/api/results/asset/Store/<name>` sums a Store's energy (`energy_in_mwh`, `energy_out_mwh`, `net_absorbed_mwh`) with the `generators` snapshot weighting, multiplied by `investment_period_weightings.years` on a multi-period network (`services/asset_results/compute.py`, `_wsum` and `Ctx.weights`). The assistant's `store-dispatch/1` figures use the `stores` weighting, the one PyPSA's Store energy balance uses, with no period-years factor.

They agree only when the `generators` and `stores` columns are equal and the network is single-period. Two tests pin the difference as a declared gap, not as the right value: `test_the_asset_route_weights_by_generators_unlike_the_answer` and `test_the_asset_route_scales_each_period_by_its_years_the_answer_does_not`.

Decide which basis the route should use (the `stores` column is the physically consistent one for a Store's energy), whether the period-years scaling is wanted there, and change the route or the answer's wording. The route has no standing-loss figure: its net absorbed energy equals the loss only over a whole cyclic horizon.

## Comments

Filed 2026-12-11 by issue 37.
