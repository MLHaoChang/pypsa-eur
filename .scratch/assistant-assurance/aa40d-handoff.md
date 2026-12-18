<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# AA 40 (d) hand-off (WIP, branch claude/aa40d-job-cancel-readback, no PR yet)

AA 40 (a) #2559, (b) #2569, (c) #2575 are merged. Issue 40 Status is still in-progress: set `done` in the (d) PR.

## Done on the branch (WIP commit)
- `pypsa-gui/backend/harness/job_readback.py`: note/read/classify/project/project_raised for the 10 tools; wired in `outcomes.py` (`CAMPUS_JOB_TOOLS`, `WRITE_TOOLS`, three branches), `effect_map.ADAPTERS`, EFFECTS rows -> read_back (campus_electrical.py, lv08_bcampus.py), union pin in `test_p3_effect_map.py`.
- `tests/assurance_acceptance/test_p3_job_readback.py`: 38 tests pass (queue rows for run_study / recommend / gridspine_run_pipeline, cuts file remove/clear, registry start of cuts job, cancel_milp and cancel_island_cuts through a shared TestCancel class incl. registry dropped = uncertain/readback_failed).
- Design per tool: queue tools read a new `solve_jobs` row (SolveJobRow, own DB session) of the project: kind + stored solver_config == request (`ce._settings`, `{action, allow_i_max}`, none); remove_cut = island_cuts.json equals `cic._state` minus the key (cuts + trials), clear = file gone; apply_gfm = `cit._plan_apply` (pure) texts for sidecar + campus file, study file gone, `gfm_applied.json` names every planned change; start_milp = `run_milp/campus_milp_basis.json` settings == `ce._settings(RunSettings(..).model_dump(), ...)` and input hashes match the copied files, + a new `_MILP_JOBS` record (process-local); apply_island_cuts = a new `_JOBS` record only; cancels: `cancelled` only when state cancelled and thread exited, `cancel_requested`/`stop_unconfirmed` while running with stop set, registry dropped = uncertain/readback_failed, nothing running before = failed.

## Still to do
1. Tests for `campus_apply_gfm_settings` (monkeypatch/use `cit._plan_apply`, write via `cit.write_island_files` + `record_applied`; wrong text, missing record change, study file kept) and `campus_start_milp` (basis via `ce._prepare_milp_dir` with `_milp_inputs` files stubbed; wrong settings, wrong input hash, old record).
2. Mutants on every branch of job_readback.py (a script is in the earlier session's scratchpad pattern: replace one text, run the test file, expect failure); run in a subagent.
3. Tests for unreadable store (a file read raising PermissionError, registry lock/thread), refused notes (`_Refused`/HTTPException -> failed), `project_raised` per kind, nothing-extra for queue tools. Check `classify` for `_file_plan` refusals when plan raises HTTPException inside note (`_refused_before`).
4. Known loose ends in my draft: `_registry_view` has an unused `note_record` parameter; `_file_plan_watch_only` watches only two GFM files; the refused path for apply_gfm should watch the same files as `_file_plan`.
5. Release-note fragment `doc/release-notes.d/claude-aa40d-job-cancel-readback.md`; issue 40 Status: done; PR body with per-tool table (tool | store read | expected value source), limits (registries process-local; gridspine queue row written best-effort by the service; queue tools watch no files; engine/model outputs not checked), G4 cancel rule; `scripts/coord/prepush.sh`; GK B (91) review (`python3 scripts/coord/whois.py gkb`), then `premerge ok`.
6. Then AA 41 (issue 41, reports/exports) and AA 43 (issue 43).
Remember: no `pytest -q` dots = pass, check exit code; ruff F811 for imported fixtures needs `# ruff: noqa: F811` at the file top; `packaging` test (`tests/test_packaging_requirements.py`) fails on unguarded `gridspine` imports (job_readback imports none).
