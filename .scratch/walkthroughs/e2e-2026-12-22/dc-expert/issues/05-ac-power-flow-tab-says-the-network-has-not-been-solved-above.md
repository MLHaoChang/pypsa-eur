# AC power flow tab says the network has not been solved, above solved energy figures

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

After Run study: 'Not run yet: The network has not been solved; run a simulation first', and below it carrier KPIs with 341,141 MWh of grid energy.

## Cause and suggested fix

Text from `backend/services/loadflow_summary.py:176`. Say that the study's solve does not keep the flows this view needs, and offer the dispatch solve.
