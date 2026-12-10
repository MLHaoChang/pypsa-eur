# LCOH input VOM still reads the static marginal cost

Status: done
Severity: minor
Area: reports (follow-up of #2499)
Source: GK B (87) E2 on #2499

## What

lcoh.py and economics.py (~line 724) read the static marginal cost for input VOM; both must change together to use the time-varying price the report now uses elsewhere.

## Resolution

`services/results/lcoh.py` and the per-asset LCOH in `services/compare/economics.py` read `links_t.marginal_cost` when the Link has an hourly price (the static column otherwise), so VOM is Σ |p0| × price_t × weight in both, per period too. Pinned by `pypsa-gui/backend/tests/test_lcoh_time_varying_vom.py`.
