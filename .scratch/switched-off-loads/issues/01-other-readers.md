<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 Switched-off loads still count in results outside the reliability figures

Status: needs-triage; partly done, checked 2026-12-30; left: Many result, cost, solve and check screens still count loads that are switched off; only a few of the listed readers were changed.
Size: L
Review: GK A2

A load with `active = False` is out of PyPSA's balance, but its `p_set` stays and a solve still writes its `loads_t.p`. The reliability engines and the solver's shortfall limits read loads through `services/adequacy/demand.loads_in_service` now. The readers below still add up every load. The list is from reading the code; none of these is reproduced yet.

## Shows an energy, a cost or a peak (first)

- `services/results/finance_case.py` (demand behind a cost)
- `services/results/load_frames.py`, `routers/results.py` (demand charts and totals, from `loads_t.p`)
- `services/results/losses.py` (losses as supply less `loads_t.p`)
- `services/results/prices_digest.py` (load-weighted price, from `loads_t.p`)
- `services/results/physical_quantities.py`, `services/results/cfe_score.py`, `services/results/baseline.py`
- `services/business_case/linked_outputs.py` (a bus's shortfall split over its loads)
- `services/asset_results/compute.py`
- `services/compare/dispatch.py`, `routers/compare.py`
- `services/run_gates_concentrator.py` (balance from `loads_t.p`)
- `services/commercial/connection.py` (peak at the connection)
- `services/dc_it_energy.py`, `services/dc_cooling_plant.py`, `services/dc_energization_timeline.py`

## Changes a solve

- `services/solver/pcs_statcom.py` (reactive demand, `q_set`; the sizing loop's own check leaves the switched-off loads out, so the two can differ)
- `services/solver/renewable_fraction.py`, `services/solver/cfe_constraint.py` (a share of demand)
- `services/solver/island.py`, `services/solver/contingency_dispatch.py` (critical load to ride through)
- `services/solver/lost_production.py`, `services/solver/dc_curtailment.py`, `services/solver/process_uc.py`
- `services/solver/assumptions.py`, `services/solver/diagnostics.py`

## Edits, checks and pictures

- `services/flow_service.py`, `services/validation_service.py`, `services/timeseries_qa.py`, `services/topology_analyzer.py`
- `services/study/engine_adapter.py`, `services/study_chain/bundle.py`, `services/time_aggregation_service.py`
- `services/profile_gen/apply.py`, `services/network_crud.py`, `services/site_scene/associations.py`
- `routers/network_profiles.py`, `routers/clustering.py`

## What to build

Each reader that adds up load takes its names from `loads_in_service`. An editor or a list that shows one load keeps showing it. Same test as the reliability readers: a network with one load off equals the network without it.

Separate and smaller: PyPSA masks a Load by `build_year` and `lifetime` when a network adds those columns itself. No reliability reader looks at them.
