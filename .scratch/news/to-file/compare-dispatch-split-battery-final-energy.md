<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06 — A split battery's energy ignores the steps its Store is built in

Status: ready-for-agent
Model tier: opus
Size: M
Blocked by: 05
Gated: GK A
Likely files: pypsa-gui/backend/services/adequacy/mc.py; pypsa-gui/backend/services/adequacy/activity.py; pypsa-gui/backend/services/compare/dispatch.py
Type: task

## What

`vintage_service.SUPPORTED_COMPONENTS` also writes steps (vintages) for a Store. The Monte Carlo never reads them. `mc.snapshot_inputs` takes the Store's final energy (`e_nom_opt`) and scales it by the charger's and discharger's power in each period. Two errors follow, one each way:

- **Too optimistic (a false pass).** The Store grows in steps and its Links do not, or not in the same proportion: the final energy counts from the first period on. Example: 20 MWh built in 2030 and 40 MWh in 2040 behind Links of 30 MW in both periods. The Monte Carlo gives 60 MWh in 2030, where 20 MWh exist.
- **Too pessimistic (a false fail).** `split_power_by_period` asks whether the parent Store row is active. Once the parent has retired, its later steps, and the battery's power, count as 0.

Since issue 05 a split battery equals the StorageUnit it was split from only when its Store's steps follow its Links' steps.

`services/compare/dispatch.py` has the same gap: it gives a split battery its final energy in every period, so the cycles of the early periods read too low. `services/compare/storage_cycling.py` already reads the Store's steps.

## Acceptance

- `StorageSpec` carries the energy per period, and the dispatch uses it; a StorageUnit's result is byte-equal to before.
- The example above gives 20 MWh in 2030 and 60 MWh in 2040, worked out by hand.
- A Store whose parent has retired keeps its later steps in service.
- Stored results that this moves read out of date, through `private_study.RULE_STAMPS` and `study_state._ENGINE_RULES`.
