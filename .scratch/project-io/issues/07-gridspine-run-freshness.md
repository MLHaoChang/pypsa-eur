# 07 A planning study's run reads stale after an edit

Status: done
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: L

Area: GK A (engine). `gridspine/drivers/status.py` `stage_status` judges a run by which files are present; `gridspine_service.update_config` rewrites `config.json` and leaves `gridspine/run/` alone. So a planning study's run reads "completed" after an edit to its config or network, in place or after a copy (bundle, Save-As: issue 01 carries `run/` byte-equal and marks nothing current). A run should record what it was computed from, and the status should read stale when that no longer matches.

Journey fit: run → wait → results for planning projects, Guided and Expert; hand-off from setup (config edits) to results.

## Done

- `gridspine/drivers/freshness.py`: `run_inputs(config)` is a path-free record (config values; content sha256 of the overlay and source files). `run_study` writes it to `run/inputs.json` before any stage.
- `stage_status(outdir, inputs=...)` adds `freshness` (`current` / `stale` / `unknown`), `stale_inputs` and `freshness_reason`; `status` stays the run's own; a stale run is not `resumable`. `unknown` (GK A conditions P07-1..5) covers a run with no record or a corrupt / unknown-format one, and a source file missing or unreadable on either side; an unknown run keeps today's `resumable`. A run whose inputs differ from the previous run's record first removes that run's summary artifacts (dispatch, loads, metrics, selection, manifest), so a failed or killed rerun after an edit leaves nothing reading current or resumable (P07-6). The content-hash cache is keyed on (path, inode, size, mtime_ns, ctime_ns), and the record is written atomically.
- `gridspine_service.get_stage_status` and `run_study_dir` judge against the config, overlay and sources as they are now.
- Follow-ups not built here: a stale badge in the GridspinePanel / AppHeader (UI), `workflow_tools._study_state` switching its mtime check to `freshness` (GK B), the `gridspine_get_stage_status` tool description naming the new fields (harness).
