Closes GridSpine coherence issue 02 (`.scratch/gridspine-coherence-2026-12-22/issues/02-campus-keeps-old-ratings-after-a-re-solve.md`).

## Changes proposed in this Pull Request

The grid checks read a campus file that was drafted once. After a new solve they went on with the old unit sizes, transformers, cables and grid fault levels. Now each run first brings the file up to the latest solve, keeps what the user typed, and says what changed.

- `gridspine/producers/campus_merge.py` merges three things: what the app last wrote (kept in `campus_drafted.json`), the file, and a new draft of the solve. A value with a source of the user's (`user`, `measured`, `datasheet`), or that differs from what the app wrote, stays and is named. Everything else follows.
- `services/campus_follow.py` plans the merge, writes it with the study's results or not at all, and writes each sentence once. The panel, the Guided tile, the workbook, the report, the compliance pack and the assistant print the same sentences.
- The frequency-cuts loop uses the same merge in each trial. `refresh_ratings` is gone.
- What cannot be merged is refused by name, with the ways on, before a study starts.

Rules that came with master:

- **Links that are one connection (`pypsa_names`).** A cable or transformer is matched by any link it stands for. Two that became one connection leave one, unless data was typed for the second: then it is refused by name.
- **Switches and interlocks.** They stay as written. A bus or branch that one names is not removed, and a new branch beside a switch is refused.
- **Load kinds.** The kind of a load that is in the file stays, and so does the default power factor that goes by it. A new load gets the site's kind.
- **Source tags.** A tag that only another version of the draft would write is no change, so files from before the tags stay as they are.
- **A unit the solve does not build.** Untouched, it goes and comes back as it was. With typed data it stays, out of service, and is named at every run.

### Rulings this rests on

- CAMPUS-RATING-1: a typed size stays, also when the solve built another.
- CAMPUS-NEW-UNIT-1 and -2: a unit that the user removed is refused by name; in a project from before the record, one the user removes again is left out and named at every run.
- GridSpine gatekeeper, on units the file never had: they are left out and named at every run, in the report and the compliance pack too.
- GridSpine gatekeeper, on comments: writing the file drops its YAML comments. The file as it was before the first such write is kept as `campus_input_before_update.yaml`.

### Who reads the kind of a unit (condition K4)

A typed kind stays when record and new draft agree on another one, so every reader below sees the file's kind.

- Study input and checks: `ingest/campus`, `ingest/load_pf`, `schema/island`, `schema/switches`, `ranking/campus`, `drivers/campus_study`, `producers/campus` (hourly table and balance).
- Load flow, fault level, sizing: `static/campus_flow`, `campus_load_pf`, `campus_sc`, `campus_reactive`, `campus_invest`, `campus_milp`, `capacity`, `ssti_uif`.
- Island: `static/frequency`, `governor`, `island_flow`, `island_hours`, `island_sc`, `island_sc_seq`; `services/solver/island` reads the kinds of the island settings, not of this file.
- Exports: `handoff/campus_bundle`, `emt_playback`, `emt_workbook`, `psse_pack`, `psse_system_cases`, `seq_writer`.
- App: `campus_electrical_service`, `campus_served`, `control_strategy`, `equipment_schedule`, `campus_follow`.

### Expectations of existing tests that changed

- `test_campus_rated_mva.py`: a typed MVA is kept; it was replaced.
- `test_campus_value_marks.py`: a size marked `user` stays through a trial, and the trial lists both sizes; it was replaced (CAMPUS-RATING-1).
- `test_campus_island_cuts.py`: a unit the solve does not build goes when nothing was typed in it; it always stayed.
- `test_campus_island_cuts_e2e.py`: a typed size keeps the loop from passing, and the note says so.
- `test_saved_solve_gates.py`, `test_ac_pf_no_stages.py`: the rows for `refresh_ratings` went with the function; `follow_project` has its own.
- `test_campus_stored_file_refusals.py`, `test_campus_du_draft.py`, `test_campus_load_kinds.py`, `test_campus_island_sync.py`: call the follow step instead of `refresh_ratings`; a refusal now starts "The grid checks did not run."
- `test_bundle_campus.py`: three more files travel with a project.
- `test_control_strategy_service.py`: the campus file must exist before island settings are applied.

