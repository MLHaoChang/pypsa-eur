<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: issues 02 and 03 (2026-12-22)

Conditions and owner decisions: comments of issue 02. Two PRs: 02 first, then 03.

## State (second session, 2026-12-22)

No PR yet. The branch holds master 3ec1ec89 plus the heads of #3074 (a4edf2ae), #3075 (8de34e4f), #3064 (9ff9fb23) and #3081 (4c6381b2).

Built, WIP, not reviewed:

- `gridspine/producers/campus_merge.py`: the gatekeeper's second answer is in. Deleted branches, a branch beside one the project does not know, and a normally open tie beside another branch are refused by name. Island blocks of existing units stay; only `ride_through_storage` and `it_load` follow a unit added or removed. `follow_solve(n, record, mine, island=, layout=)` drafts, merges, counts the hours above a kept MW and renews the balance line; `campus_study.follow_project` is the backend's seam. The island merging and its tests were taken out for 03: they are in commit f5c62aaf (`_merge_block`, `_merge_island`, `_legacy_block`).
- The record in 02 keeps the record's own island blocks, not the new draft's, so 03 can tell a typed value. A record made without an earlier one has no island block for units that stayed: 03 must read that as "not known", not as "typed".
- `pypsa-gui/backend/services/campus_follow.py`: record, backup, plan, write, lock, every sentence. Wired in `run` (plan in prepare; file and record written after the publish, only if the file is still the one read), `enqueue_run`, `draft`, `save_campus`, `refresh_ratings`/`_rerun`, `write_island_files` (409 when the campus file moved), `get_state` (`campus_follow`), `project_contents`, `solve_capture`/`solve_queue` (the campus file counts by its `f_hz` only).
- Frontend: `CampusFollowLines.tsx` (block, tile, link), `CampusElectricalPanel.tsx`, `hubDesign/chapters.ts`, `ChaptersSection.tsx`.

Test results so far: see the hand-off message; the 125 backend files that touch these modules have not been seen to pass.

Open questions, sent to GK A2 (4), no answer yet; the code follows the recommended answers:

1. The draft draws a Link that never conducts as a closed branch, also beside a conducting one. The merge refuses such a branch by name; an issue for the draft is still to be opened.
2. Only the membership of `ride_through_storage` and `it_load` follows in 02.

To do for 02:

- Run the affected backend tests and fix or name each changed expectation. Known: `test_a_refreshed_mva_does_not_keep_the_tag...` (a typed MVA is kept now); `test_an_unchanged_hub_refreshes_nothing_when_only_the_island_settings_moved` should still hold; `test_the_island_readers_no_longer_take_one_unit_per_element` greps `refresh_ratings` for `units_by_pypsa_name`, which now sits in `campus_merge._check_splits`; `test_campus_island_cuts_e2e.py:124` patches `refresh_ratings` with a one-argument lambda, and the run now follows by itself.
- A campus file written by hand, without names or with fewer buses than the project, is now refused (strict reading of CAMPUS-NEW-UNIT-1). Check that the tests and templates show no harm; if they do, ask the gatekeeper.
- New tests for `campus_follow`: record round trip, unreadable, hostile and oversized records, backup written once, an edit between plan and write, requester refused before the publish, layout changed (R8), run twice reads fresh, the re-solved eh_datacenter case gives the redrafted fault levels, one cuts trial failing because of a kept rating and one for another reason (that message is not built yet), `solve_capture` with a campus file whose ratings changed.
- `campus_file_behind` needs a fragment in `pypsa-gui/tool-error-kinds.d/`; the `campus_get_study` description must name `campus_follow`; the compliance workbook (`views_grid._grid_code`), the report and the compliance pack must print the lines.
- `RunGridChecks.tsx` needs the campus file link beside a refusal. Shots, release note, mutants, mp-code-review, prepush.
- Writing the file drops its YAML comments, as the cuts loop did before; name it in the PR body.
- Neighbours: Staged availability's slice 2 (#3080, by its PR body) covers the FMECA and RBD panels only, so it does not touch these functions. Its session in the brief is inactive, so nobody confirmed it.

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

## 03

One writer, `_write_island`, also updates the campus file; if the file cannot take the edit, the settings are saved, the reason shown and the run reads out of date. Island pin in `_stale` (`run/island_used.json`); runs without it are compared by content.

## Neighbours

- The #3074/#3075 session plans no more changes to these functions. Its later work (issue 12, slice 2: transformers) may build on `merge_campus`; it asked for the name and PR number.
- GridSpine 01: PR 2 will change `get_state` (a field from `solve_check.json`) and perhaps `get_investment`, not `_stale`, `run`, `enqueue_run`, `_write_island`, `draft` or the cuts module. It needs `checked_solve` before any draft and `_solve_unchanged` after it. #3081's head is now 4c6381b2 (merged here at 45bd0971).
- Staged availability (#3080) was asked whether slice 2 touches the same functions; no answer yet.
