# Saving unchanged solver settings marks a fresh run out of date

Status: needs-triage
Severity: minor
Area: solver settings (found by a test of #3153; reproduced through the routes)

`GET` then `PUT /api/simulation/solver_config` with the same values, after a solve, turns the optimisation from
fresh to stale. `SolverConfig.mip_time_limit_s` is declared `float = 0`: the default is the integer 0 and the saved
value is 0.0, so the fingerprint's text differs. Changing the default to 0.0 would mark every saved run out of date
once. Better: write whole numbers the same way in the fingerprint, in the form the recorded ones already have.
