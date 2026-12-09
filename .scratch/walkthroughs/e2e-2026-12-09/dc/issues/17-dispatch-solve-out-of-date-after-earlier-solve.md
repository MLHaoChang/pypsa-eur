# After Run study then the dispatch solve, the dispatch solve itself reads "Out of date" while Guided says nothing was edited

Status: needs-triage
Severity: minor
Area: dc (found taking the real-app shots for #2483, DC-02)

## What I saw

Data Center Energy Hub template. Site lat/lon entered in the Readiness "Open here" drawer, then Run study, then the dispatch solve, queued with `POST /api/simulation/queue` from the browser session. Expert › Results › Summary then shows:
- the reliability row "Expected shortfall 0.6 h/yr, from the earlier solve" (correct, DC-02);
- the "From the dispatch solve, …" source line with an "Out of date" badge;
- the header "Run study (1 out of date)".

Guided's study record says `edited_since_study === false`, so the two disagree about whether anything changed. Shot: `.scratch/walk-fix-2483/shots/02-expert-summary-reliability-row.small.png`.

## To check

Whether the provenance graph (`services/provenance_graph/runs.py`, `flow_service._run_states`) counts the lat/lon set before the solve as a later edit to the optimisation, or whether the API-queued solve is not recorded as the latest optimisation run. It may be an artefact of the API-queued solve rather than a user-reachable path: reproduce with the in-app solve button first.
