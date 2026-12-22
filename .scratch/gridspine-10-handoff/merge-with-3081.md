# Merging master into #3077 once #3074 and #3081 are on it

Rehearsed on 2026-12-22: #3077 at 8666ab44, #3074 at a4edf2ae, #3081 at 5e9afb47. Check that their final heads are the same.

- **#3074:** only the issue README table. Keep both rows (25 and 30) and both sentences about them.
- **#3081:** `drivers/study.py`, `drivers/year_study.py`, `services/gridspine_service.py`. `resolve_3081.py`, run from the repository root while those three hold conflict markers, resolves them:
  - `run_study` takes both `project_file` and `network_sha256`.
  - `dispatch_from_network` keeps #3077's digest from before the load, and hashes again after it for #3081's check: `SourceChanged` when either differs from the judged file.
  - `_run_checked` (#3081) passes `project_file=_project_file_behind(config)` too.
- **Tried after it:** `test_gridspine_network_source.py` and `test_gridspine_router.py`. Two tests fail, the rest pass:
  - `test_a_reused_dispatch_says_when_its_project_was_edited`
  - `test_the_queued_run_of_a_reuse_knows_the_project_behind_it`
- **Not tried:** the engine tests, #3081's own tests, the rest of the backend.

## The question for GK GridSpine

The project behind a reused dispatch was saved again. #3077 runs the reuse and writes the "changed" note. #3081 refuses the run with a 409 (`check_dispatch_source`).

- A (recommended): the app refuses, as #3081 does. The note stays for the status of a run that was made before the project changed, and for a run started without the app. The two tests then expect the 409 for the rerun and the note in the status.
- B: the app runs it with the note, and #3081's refusal goes for a reuse.

The two PRs also find that project in different ways: #3077 through the stored `config.json` files, #3081 through the check file beside the run. Ask whether one should go.
