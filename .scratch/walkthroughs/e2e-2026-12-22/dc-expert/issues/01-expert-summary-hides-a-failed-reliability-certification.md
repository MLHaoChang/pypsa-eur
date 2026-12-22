# Expert Summary hides a failed reliability certification

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

After Run study on `eh_datacenter`, Guided says 'Not certified: about 44.4 h/yr of shortfall vs a 3 h/yr goal'. Expert Summary for the same run says 'Reliability: 0 MWh unserved of 382.44 MWh allowed', with no word of the verdict. API `eh_review`: `verdict: fail`, `mc_lole_h_per_year: 44.42`. Staged: 47.4 h/yr against '0 MWh unserved of 5.51 GWh allowed'.

## Cause and suggested fix

`SummaryTab.tsx` `headline.reliability` prefers the energy-not-served target over `studyReliability`. Show the study verdict first when there is one. About 10 lines. Planned for the fix PR.
