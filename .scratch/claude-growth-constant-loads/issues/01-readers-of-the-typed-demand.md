# Some pages still read the demand as typed, without its growth

Status: needs-triage

Found with E1-08. The solve scales every load by its growth, but these readers take `loads_t.p_set` or `loads.p_set` as typed. Two pages can then show different peaks for one project. This holds for loads with a profile too.

The solve's demand is `services/adequacy/demand.py`: `lp_demand_frame(n, cfg)` before a solve, `solved_demand(n)` after it.

## Shows a peak

- `services/adequacy/site_peak.py`: `named_load`, `_fixed_load`
- `services/adequacy/eh_setup.py`: `_peaks`

## Works out other figures

- `services/results/finance_case.py`: the island case's critical load (`island_critical_load_mw`)
- `services/adequacy/levers.py`: the yearly demand
- `services/adequacy/rbd.py`: the reliability diagram
- `services/dc_energization_timeline.py`
- `services/solver/diagnostics.py`: the peak in the solve's hints
- `services/adequacy/stress_bundle.py`: the choice of the stress weeks
- `services/adequacy/archetypes.py`, `_component_load`: which part of the network is the hub
- `sizing_loop_runner.py`, `_bus1_load`

## To decide first

Which planning year such a figure shows: the first, the last, or the largest.

## Done when

Each reader above uses the solve's demand and names its year, and one test per page has a growing load.
