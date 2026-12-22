<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: issues 02 and 03 (2026-12-22)

Conditions and owner decisions: comments of issue 02. Two PRs: 02 first, then 03.

## State (third session, 2026-12-22)

No PR yet for 02. The branch holds master 3ec1ec89 plus the heads of #3074 (a4edf2ae), #3075 (8de34e4f), #3064 (9ff9fb23) and #3081 (4c6381b2), all still open.

Built and tested for 02:

- GK A2 (5)'s rulings T1-T6 and L1, L2 (`campus_merge`, tests in `test_campus_merge.py`); T7 is issue 33.
- `tests/test_campus_follow.py`: the record, its hostile forms, the backup, an edit in between, the refusals, the queued-solve check, the redrafted fault levels, and the lines in the workbook, the report and the compliance pack.
- The cuts loop's note when a typed size stays below the solve (`campus_follow.kept_ratings`, job field `note`), the error-kind fragment, the tool descriptions, the Guided run button's link, the release note.
- Changed expectations to name in the PR: `test_campus_rated_mva.py` (a typed MVA is kept, was replaced), `test_campus_island_cuts_e2e.py::test_a_typed_size_keeps_the_loop...` (was "without the refresh": a run follows by itself now), `test_bundle_campus.py` (three more files), stubs with `may_write` in `test_campus_island_cuts.py` and `..._viewer_role.py`.
- Not ours: 10 tests of `assurance_acceptance/test_p3_job_readback.py` fail on #3081's own head; its session was told.

Reviewers rotate often; look up their ids with `list_sessions`. Open with them:

- GK A2 (6), session_01G7qCuo7q3Z5VPr3XuTsj1A: files with fewer units or buses than the project (proposal: only what is new since the record is added or refused; without a record it is left out, named and kept in a `left_out` list), and the plan for the false "all pass" PR.
- UX (63), session_01G7qCunPtuR2hUjVecTMxPV: four texts.

Separate PR first: the false "all pass" of the cuts loop, branch `claude/campus-cuts-false-pass` from master (failing tests committed, fix after the GO).

To do for 02: the `left_out` rule after the ruling, shots, mutants, mp-code-review, prepush, merge master once the four PRs have landed. Name in the PR body: writing the file drops its YAML comments, as the cuts loop did before.

- The record in 02 keeps the record's own island blocks, not the new draft's, so 03 can tell a typed value. A record made without an earlier one has no island block for units that stayed: 03 must read that as "not known", not as "typed".
- The island merging and its tests were taken out for 03: commit f5c62aaf (`_merge_block`, `_merge_island`, `_legacy_block`).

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

UX (63), 22 December: the exact words, checked as texts only. Built in `campus_follow` and `CampusIslandCutsSection`.

- End of text 5: "The load flow uses the solve's power in those hours, and the fault levels use your rating."
- Cuts loop that ended with something still failing and a kept size below the solve's: under "The loop ended: …", warning colour, Expert only. Over five units: five names, then "and N more units are also below what the solve built". It must not stand under a line that says all pass.
- New open tie (text 3): a line to check, but the last of them. Branch the solve opens (text 4): remove it "in the Text view"; a test that the next run then neither refuses nor adds it back.
- Units or buses the file never had (text 5): one line, five names, then "and N more"; before text 3; at every run while it holds; also in the report, the compliance pack and the assistant. Quote GK A2's ruling in the PR body.
- The verdict of the cuts loop when no cut is proposed although failures remain (today "all pass") belongs to the separate PR.
- More shots: the cuts text with one unit (Expert, light and dark), and one block with texts 3, 4 and 5.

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
