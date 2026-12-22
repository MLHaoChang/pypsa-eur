# PR 2b: does the island study still describe the network

Stacked on `claude/island-study-not-checked` (PR #3078). Conditions F1-F9: `.scratch/walkthroughs/e2e-2026-12-22/microgrid/issues/03-island-study-checked-nothing-reads-pass.md`. No code yet.

## Design found so far (not yet proven by a test)
- File side: same bytes (`_file_digest`, sha256) -> unchanged, no load. Other bytes (re-saved or re-solved) -> the input digest of the file, cached by `_file_key`. `workflow_tools` (line ~52) already hydrates a detached context from the project folder; reuse it for that digest.
- Open side: `services/dirty_state.is_dirty(ctx)` says whether the open project has unsaved changes. Record the open digest at run time only when open and not dirty. Not dirty now -> the file side decides. Dirty now -> compare open with open; no open digest recorded -> unknown, never edited.
- Guided source: served run id, `eh_report.report_freshness`, and the solved file's own digest (F5).

## Readers of island_study.json (grep, F7)
- To go through the one function: `campus_electrical_service.get_island` (GET /island; also `routers/results_displayed.py` and `harness/displayed_adapters.py`, which read it), `adequacy/grid_readiness.py:272`.
- To check: `harness/edit_card_campus.py:476` (existence only), `harness/campus_file_readback.py:82` (names the file), `services/project_contents.py:159` (file list).

## Solver outputs read (F2)
- `island.py:2016-2042` (`_solved_nom`, `_storage_p`, SoC) read p_nom_opt and dispatch, for the hourly tables. Whether `island_study`'s own path reaches any of them is to be traced.
