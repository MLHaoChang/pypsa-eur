# After Run study the Expert capacity tables, FMECA and COPT leave out what the study built

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

Capacity expansion > Build says '0 assets expanded' and 'No capacity-expansion costs' under KPIs of 2.21 M EUR new investment; Summary and Guided say 36.67 MW of new genset. Staged is the same (11.3 M EUR, 0 assets). The FMECA tab and `fmeca.xlsx` have no `genset_new` row, while the results workbook, made from the same run, has one and gives the gensets cut-set order 3 instead of 2.

## Cause and suggested fix

The KPIs read the study's own solve; these readers use the project network, where `p_nom_opt` is 0 (`GET /api/network/generators`: genset_new p_nom_opt 0). COPT lists 5 units, so it probably has the same gap (not traced). Read the sized units from the served solve. Size not estimated; engine review likely.
