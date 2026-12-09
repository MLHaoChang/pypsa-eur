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

## Comments

**Diagnosis (2026-12-09, fingerprint-family session).** Neither the lat/lon set nor the study causes it, and it is not only an API artefact. The cause is the **first save after a solve** on a project whose `user_ts` store is still empty, which is every fresh template project.
- The save calls `_backup_network_ts_to_user_ts(n, store=ctx.user_ts)` (`routers/projects.py`, `persist_user_ts`). That copies the network's own input `_t` profiles into `ctx.user_ts` (`services/user_timeseries.py`, `store[key] = series.copy()`): on the DC template, `rooftop_pv` p_max_pu and the `cooling`, `it_load` and `offices` p_set.
- `_network_input_fingerprint` hashes `ctx.user_ts` as its tail (`services/workflow_tools.py`, `sorted(ctx.user_ts.items())`), so the same data is now counted twice. The fingerprint moves although no input changed. The solve recorded 54 parts; after the save there are 58.
- The queue worker saves after every completed solve (`services/solve_queue.py`), so an API-queued solve is stale straight away. An in-app Run then Ctrl+S or autosave gives the same result.
- `edited_since_study` stays false because a save crosses no edit seam. Once `user_ts` is filled, later solves stay consistent.

Minimal reproduction: `from_template/eh_datacenter`, then `POST /simulation/run` (the verdict is fresh), then `POST /projects/<name>` (save). The optimisation verdict now reads stale.
The fix is a fingerprint-rule choice. It went to GK A (48) with options.
