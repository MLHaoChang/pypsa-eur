# Island engine: survival check, cuts verdict, cut estimate

Status: done (#3095); merged 2026-12-24, checked against master 2026-12-30
Severity: minor
Area: microgrid (e2e walkthrough 2026-12-22)

1. `services/solver/island.py:281`, `services/adequacy/island_survival.py:224`: the survival check fails a plan the solver proves feasible (battery that is charging). `test_6_survival.py`.
2. `services/campus_island_cuts.py:162`, `:333`: 'all pass' while the bridge check fails at 24 hours; not reached with the shipped open tie. `test_4_cuts.py`.
3. `services/solver/island.py:1053`: the cut estimate can name a unit not built yet; needs edited costs.
