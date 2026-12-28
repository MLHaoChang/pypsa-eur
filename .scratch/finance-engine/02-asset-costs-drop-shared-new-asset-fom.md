<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 — `engine._asset_costs` drops a new asset's FOM when the counterfactual shares its key

Status: done (E5-02)
Found by: DC chain 44 (#2317), GK B (82) review condition 5 on LIFECYCLE-RATE-1. Engine left unchanged in that PR.

## What

`services/finance/engine.py` `_asset_costs` books the cost part of every actual line whose key is **not** in `{ln.key for t in case.counterfactual for ln in t.lines}`. The shared set holds more than the site's bill, commodity and connection lines. On the shipped templates it also holds the new assets' own keys, for example:

- eh_h2_hub: `asset:fom:Generator:solar_new`, `asset:fom:Generator:wind_new`, `asset:fom:Link:fuel_cell`;
- eh_microgrid_staged: every `asset:fom:Generator:pv_new_*` and `asset:fom:StorageUnit:bess_new_*`.

So their fixed O&M never reaches `_asset_costs`, and through it the LCOE `value` (`inc_net + _asset_costs`). It is only in `inc_net`, as a difference from the counterfactual.

## Question for the engine

Should `_asset_costs` book a shared line's incremental cost (per year, max(0, actual cost − counterfactual cost)), as `study_chain/lifecycle_cost.from_finance_result` does after #2317? Or is leaving it in `inc_net` right for the LCOE identity? Answer before any change, with a hand example on eh_h2_hub, because the LCOE pins would move.

## Comments

Answered by E5-02 (`.scratch/claude-lcoe-contract-settlement/issues/02-divide-by-the-added-energy.md`): `_asset_costs` is gone. `added_energy.added_costs` counts the owner's own units with the change of their cost against the comparison site, shared keys included.
