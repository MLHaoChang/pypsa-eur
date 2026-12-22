<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: issues 02 and 03 (2026-12-22)

Conditions and owner decisions: comments of issue 02. Two PRs: 02 first, then 03.

## State

Branch `claude/gridspine-coherence-02-03-campus-follows-solve`, no PR yet. Base: master 3ec1ec89 plus the heads of #3074 (a4edf2ae), #3075 (8de34e4f), #3081 (45bd0971) and #3064 (9ff9fb23), merged in. Merge their later commits, or master once they land.

Done: `gridspine/producers/campus_merge.py` (`merge_campus(record, mine, new)`, `legacy_record`) and `tests/gridspine/test_campus_merge.py` (36 pass). Pure functions on the mapping under `campus`; nothing calls them yet. No mutants, review or prepush run yet.

Choices in the merge that the gatekeeper has not ruled on:
- a branch the user deleted stays out and is named (`left_out`), not refused: users replace one transformer by two;
- a new branch between two buses of the file is added like a unit (told to the gatekeeper, no answer yet);
- a typed value the new control mode does not take is dropped and named (`dropped`);
- a campus `f_hz` that differs from the network's own `meta["f_hz"]` makes the draft refuse.

## Measured on master (eh_datacenter; genset_1 10 to 20 MW, new 30 MW genset and 25 MW battery, load +5 %, AC links x1.6)

Max fault level, IT bus / MV bus in kA: run again 17.72 / 9.37 (stale False); after `refresh_ratings` 25.39 / 16.26; after a redraft 31.18 / 16.58. The rest is the transformers and `ride_through_storage`.

## Design for the rest of 02 (not built)

- New `services/campus_follow.py`: `plan(project, nc, text)` checks the solve (`ce.checked_solve`, `_solve_unchanged`), the layout (R8) and the split units (keep `refresh_ratings`' messages, prefix "refreshing the ratings"), drafts with the file's `f_hz`, merges, and returns the new text, the record and the notes. `ce.py` guards gridspine imports; follow that.
- `refresh_ratings` calls `plan` and writes; it keeps its return shape (`{unit, field, from, to}`, `{unit, added: True}`) for `apply_loop` and `CampusIslandCutsSection.tsx`. Its source must still mention `units_by_pypsa_name`, or change the test that greps for it.
- `run`: `plan` in the prepare stage, on the `nc` the run reads (a Guided study has its own); the merged spec is used in memory; after `_publish_run`, write the campus file and record under the campus lock, only if the bytes are still those read. The requester check (R5c) goes before `_publish_run`; `run_queued` has `job.enqueued_by_user_id` and the project id. `enqueue_run` calls `plan` too, so a refusal answers the request.
- Record `campus_electrical/campus_drafted.json`: written by `draft`, the run and `refresh_ratings`; not by `save_campus`. Tuning and control strategy write both files, so in 03 they update the record.
- Lock order: run lock, sidecar lock, campus lock. The appliers read the campus file well before `write_island_files`: compare the old text under the lock and answer 409 when it moved.
- Notes, hours above a kept rating, and `_balance_note` (its `ac` must include the critical bus a layout removes) go to a JSON file in the run directory, read by `get_state`, chat, report and compliance pack.
- Known expectation changes: `test_a_refreshed_mva_does_not_keep_the_tag...` (a typed MVA is now kept) and the `drafted_at_08` tests in `test_campus_rated_mva.py` (the settings' power factor now follows).

## 03

One writer, `_write_island`, also updates the campus file; if the file cannot take the edit, the settings are saved, the reason shown and the run reads out of date. Island pin in `_stale` (`run/island_used.json`); runs without it are compared by content.

## Neighbours

- The #3074/#3075 session plans no more changes to these functions. Its later work (issue 12, slice 2: transformers) may build on `merge_campus`; it asked for the name and PR number.
- GridSpine 01 (#3081) and Staged availability (#3080) were asked whether later work touches the same functions; no answer yet.
