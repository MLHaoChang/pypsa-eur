# Staged likely range shows 18-year hours as h/yr

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

Staged template, Stress & FMEA: 'Expected shortfall 47.4 h/yr ... likely range: 606.6 h/yr to 1,101.0 h/yr'. API: `lole_ci` [606.6, 1101.0] is per horizon, `horizon_years` 18, so the range is 33.7 to 61.2 h/yr. The Guided results card uses the same helper (by reading; the Guided staged page was not opened).

## Cause and suggested fix

`loleCi` in `hubDesign/cards/ResultsCard.tsx` returns the raw interval. `certificationHeadline(report).ci` already converts it: return that. About 3 lines. Planned for the fix PR.
