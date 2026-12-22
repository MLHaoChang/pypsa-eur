# Staged projects: the certificate's per-stage shortfall is 0 while the total is 87.6 h/yr

Status: ready-for-agent
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`eh_microgrid_staged` in the app: `lole_h_per_horizon` 1576.8, `by_period` 2027/2030/2035 all 0.0.
Cause: `services/adequacy/critical_feeders.py` `compose` (and `bound_undrawn`) match `str(label)` against `by_period` keys, but the MC keys them by integer period, so the feeder is added to the total only.
Repro: `repro/by_period_int_keys.py` prints `str 60.0 {20, 40}` and `int 60.0 {0, 0}`.
Fix (~6 lines): match on `str(key)`. Adequacy code: plan to GK A first. No screen found that shows `by_period` today.
