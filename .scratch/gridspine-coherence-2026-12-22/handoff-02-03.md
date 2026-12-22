<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: issues 02 and 03 (2026-12-22)

Conditions and owner decisions: comments of issue 02. Two PRs: 02 first, then 03.

## State

Branch `claude/gridspine-coherence-02-03-campus-follows-solve`, no PR yet. Base: master 3ec1ec89 plus the heads of #3074 (a4edf2ae), #3075 (8de34e4f), #3081 (45bd0971) and #3064 (9ff9fb23), merged in. Merge their later commits, or master once they land.

Done: `gridspine/producers/campus_merge.py` (`merge_campus(record, mine, new)`, `legacy_record`) and `tests/gridspine/test_campus_merge.py` (36 pass). Pure functions on the mapping under `campus`; nothing calls them yet. No mutants, review or prepush run yet.

## Gatekeeper's second answer (GK A2 (4), 2026-12-22), to build into the merge

- A deleted branch (in the record, not in the file) is REFUSED by name, like a unit. The code and `test_a_branch_the_user_deleted_stays_out_and_is_named` do the opposite (`left_out`): change both.
- A new branch between two buses of the file is added and named as assumed; a new bus is refused by name. But if the file already has a cable or transformer between the same two buses with no `pypsa_name`, or with one the network does not have, refuse and name both: the path would count twice.
- A branch that is switched off or never conducts goes in exactly as the draft draws it; a parallel normally open tie must not become a closed path. Test it.
- "Named as assumed" says which values are typical and which are the project's (a line's r, x, length and rating are the project's).
- An added unit takes its island block from the settings, else the preset or default. Test that the added case gives the redrafted fault levels.
- Cuts loop: the tests that pin the overwriting change; name them in the PR body. Test one trial failing because of a kept rating, and one failing for another reason where the message does not blame the rating.
- Split. In 02: R1, R3, R4, all of R5, R7 for ratings, R8, R9 for the record and backup, the cuts loop. In 02 the island blocks of existing units are LEFT ALONE and the body says they still do not follow (issue 03). In 03: R2, R6, R7 for island fields, R9 for `island_used.json`, R10. The merge already merges island blocks, so 02 needs a switch, or that half held back.
- Each PR: GK A2, a second pass, and security. The two owner decisions were not yet in owner-decisions.md; the gatekeeper checks that at review.

Not ruled on: a typed value the new control mode does not take is dropped and named (03); a campus `f_hz` that differs from the network's own `meta["f_hz"]` makes the draft refuse.

## UX (61), plan GO, checked again on the PR

Place
- Expert: the block goes in `ResultsSection`, directly under the out-of-date line, once. It belongs to the run on screen.
- Guided tile: only lines to check (added, kept, kept but too small), at most two, then "(N more) Show all"; the rest as one line, "4 values updated from the latest solve." No second link beside "Open the grid checks".
- A refusal shows where run refusals show today, under the Run button in both modes, not in the block.
- Texts 2 and 7 carry one link, "Campus file >", in both modes: `openCampusFile()`, then `requestPanelSection('campusElectrical', 'campus_file')`.

Rules: the backend writes each sentence once and panel, report, compliance pack and assistant print it. Names in curly quotes; every value has a unit; lines to check first, in the warning colour; updated and removed muted; fold after 5; singular and plural forms.

Texts
1. Updated from the latest solve: “genset_1” from 10 to 20 MW.
2. Added with assumed typical data: “genset_new” (30 MW). Check its data in the campus file.
3. Removed, because the latest solve no longer builds it: “bess_new”.
4. Your value is kept: “genset_1” is 12 MW in the campus file. The latest solve built 20 MW.
5. The solve runs “genset_1” above your 12 MW in 310 hours, by up to 8 MW. (Joined to 4 for the same unit, plus one sentence on what the checks did with the excess; "modelled hours" if they are not hours of the year.)
6. Your value is kept: the droop of “bess_new” is 2 % in the campus file. The island settings say 4 %.
7. The grid checks did not run. The latest solve built “genset_new” (30 MW), but it was removed from the campus file. Add it there in the Text view, or draft the file again, which replaces your edits.
8. This project was saved before the app recorded which values it wrote, so all of these were taken as the app's own. If you typed one of them, enter it again in the campus file. (Then each value, old and new, as in 1. Name the backup file only if the user can reach it from the app or an exported project.)
9. The hub was solved with the earlier island settings. Solve it again, then run the grid checks again. (A state: it goes once the hub is solved again.)

For 03: after an island edit `campus-results-stale` says "The island settings changed after this run. Run the study again before using these numbers." (or text 9 when it applies), and the Guided tile's reason names the same cause, returned by the route as data. Saving the island settings confirms "The campus file has the new values too.", or text 6 when a typed value was kept.

Shots (`.small`, cropped): Expert block with every kind of line, light and dark; Guided tile; the refusal in both modes; the older-project block; for 03 the out-of-date line, the Guided tile after an island edit, and the save message.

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
- GridSpine 01: PR 2 will change `get_state` (a field from `solve_check.json`) and perhaps `get_investment`, not `_stale`, `run`, `enqueue_run`, `_write_island`, `draft` or the cuts module. It needs `checked_solve` before any draft and `_solve_unchanged` after it. #3081's head is now 4c6381b2 (merged here at 45bd0971).
- Staged availability (#3080) was asked whether slice 2 touches the same functions; no answer yet.
