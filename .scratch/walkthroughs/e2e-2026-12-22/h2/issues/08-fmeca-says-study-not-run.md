# H2 and ammonia walk 08: fmeca says study not run

Status: needs-triage
Severity: minor
Evidence: seen live in the app

## What was seen

Expert Stress & FMEA after a finished study: "Not run yet. The reliability study has not run." The study ran; this site type has no LOLE. Also grid supply has no outage data but shows a criticality of EUR 1,900 m, about the full critical peak x 8760 h x VoLL (cause not checked).

## Where to look

pypsa-gui/frontend/src/pages/results/RamSummary.tsx: say not modelled for this site type.
