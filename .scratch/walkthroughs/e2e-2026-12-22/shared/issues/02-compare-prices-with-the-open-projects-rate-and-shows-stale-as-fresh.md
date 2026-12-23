# Shared walk 02: Compare uses the open project's discount rate for every project, and shows edited inputs as a fresh run

Status: needs-triage
Severity: major
Area: shared layer (e2e-2026-12-22)

## What happens

(a) Project A (3%) summarised while B (12%) is open: A's gas capex goes from 2,148 to 4,279 EUR with A unchanged. (b) Solve, change a marginal cost from 20 to 25, save, open Compare: opex 2,800 becomes 3,500 and LCOE 20 becomes 25, figures no run produced, labelled `fresh`; the headline route says `out_of_date`. Contradicts PG13-STALE-1.

## Where

`routers/compare.py` `_live_solver_config` (use `_project_solver_config(directory)`), and serve the solve snapshot with an out-of-date state.

## Evidence

Both reproduced in-process by the code review.

Seen in the browser: Compare reads diesel opex 4.58 M EUR where Results says 2.75 M EUR; the assistant's summary tool returns 4.58 too.
