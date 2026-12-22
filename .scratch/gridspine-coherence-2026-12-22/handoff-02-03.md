<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: issues 02 and 03 (2026-12-22)

Conditions and owner decisions: comments of issue 02. Two PRs: 02 first, then 03.

## State (fourth session, 2026-12-22)

No PR yet for 02. The branch holds master 3ec1ec89 plus the heads of #3074, #3075, #3064 and #3081, all still open. Reviewer: GK A2 (7), session_01G7qCum1SXEXYRsTHvfB9zh, who takes the verdict on 02 and 03; UX (63), session_01G7qCunPtuR2hUjVecTMxPV.

Built and tested: everything from the third session, GK A2 (6)'s rules 1-5 and M1-M6 with the answers a-c, and CAMPUS-NEW-UNIT-2. `merge_campus` takes and returns `names` (`left_out`, `restored`), kept in `campus_drafted.json` beside the campus. A value whose source alone was typed is kept without a line. `test_campus_merge.py` 63 pass; of `test_campus_follow.py` (49) all 46 passed before the last change, and after it the 33 that touch it. The other backend files that name these modules (`prepush.sh --plan` lists them) have NOT run on this code, nor has `test_campus_island_cuts_e2e.py`.

To do for 02, in this order:

1. UX's second answer, below: three texts and the order of the lines. Not built.
2. The findings of mp-code-review on a68babc0, below. Standards half: no hard violation; long functions `merge_campus` and `_lines`, `SECTIONS` and `WORD` in both modules, the refusal link matches on prose instead of the error kind (`isCampusFileRefusal`).
3. Mutants on `campus_merge.py` (38 killed of about 400 when stopped) and on `campus_follow.py`, `campus_island_cuts.py` (not started). Survivors so far, line numbers of a68babc0, to be tested or argued:
   - `campus_merge.py:153  if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)): → if False:`
   - `campus_merge.py:272  if base is None: → if False:`
   - `campus_merge.py:604  if not _assumed(el, *_RATING): → if False:`
   - `campus_merge.py:632  if not _assumed(pcc, *_GRID): → if False:`
   - `campus_merge.py:144  if a is _MISSING or b is _MISSING: → if False:`
   - `campus_merge.py:151  if isinstance(a, dict) and isinstance(b, dict): → if False:`
   - `campus_merge.py:602  if 's_mva' not in el: → if False:`
   - `campus_merge.py:617  if not any((_same(sn, s) for s in STANDARD_MVA)): → if False:`
   - `campus_merge.py:181  if name is None: → if False:`
   - `campus_merge.py:614  if not _assumed(el, *_TRAFO): → if False:`
   - `campus_merge.py:632  if not _assumed(pcc, *_GRID): → if not not _assumed(pcc, *_GRID):`
4. `ruff check` on `campus_merge.py` (import order, docstring style). The related backend files in the background with output in a file, `prepush.sh`.
5. Shots: `shots-02/` has the block with every kind (light, and dark if present), the older project, texts 3 to 5 together, both refusals, the tile and the cuts text. `shots-02/seed.py` and `shoot.mjs` made them against a local backend; the texts of 1. change some of them. Extra ones UX wants: text 1 with six units, and refusal 4 in both modes.
6. Merge master once, when the four PRs and the cuts-loop fix have landed; open the PR.

Spec findings of mp-code-review on a68babc0. A helper agent reported them: 1-4, 6, 7, 9 and 10 it ran through the merge or line functions, 5 and 8 it read in the code. None is fixed or reproduced by a test yet; write the failing test first.

1. A hostile record gives a 500 (R7d, M6): `{"campus": {"pcc": {}}}` (KeyError bus); `ride_through_storage` or a unit's `it_load` as `3` or `[{}]` (TypeError). `_well_formed` must refuse them.
2. Hand-written files that run today are refused (rule 4, c), because `follow_solve` drafts and checks the splits first: a generator with an unmapped carrier, a project without an `eh_poc` bus, a generator split by hand with `pypsa_share` and no layout (that one with a record too).
3. "Apply" of the GFM settings or the control strategy (`write_island_files`) changes a unit's island block but not the record, so a battery that then goes is refused with "you typed data for it".
4. A typed kind is refused, not kept (R1): record pv, file wind, draft pv. Ask GK A2 (7) whether it should be kept and named.
5. Cuts loop (R5c): when access goes during the study after `refresh_ratings` wrote the file, the new campus file stays beside the old results, and after a refusal, a cancel or an error the lines of that update are lost, the R7c list among them.
6. An unreadable record is told only when something was updated or removed (R7d); when units were only added, a backup is written but not named (R7c).
7. `cables: null` in the campus file: AttributeError in `_beside` when a cable is new.
8. R5a: `cit.apply_settings` writes the sidecar with only the campus lock held, so an island save between plan and write is overwritten. It did so before this change.
9. Wrong sentences: a typed load reads "The latest solve built 5 MW"; the Guided tile counts a removed unit and a line with several fields as "1 value updated".
10. R7c wants every value with both numbers, but `FOLLOWS` hides s_mva beside p_mw and vk, vkr, pfe, i0 beside sn_mva, also in the first run without a record.
11. No test covers 1-7; the R5c test covers `ce.run`, not a refusal inside the loop's rerun.

Changed expectations to name in the PR: `test_campus_rated_mva.py` (a typed MVA is kept, was replaced), `test_campus_island_cuts_e2e.py::test_a_typed_size_keeps_the_loop...` (was "without the refresh"), `test_bundle_campus.py` (three more files), stubs with `may_write` in `test_campus_island_cuts.py` and `..._viewer_role.py`. Also name there: GK A2's rulings, that writing the file drops its YAML comments, and the size (about 2,300 lines with tests, 03 split off).

Order with the cuts-loop fix (session_01G7qCunUpamaDFfMJjptouN, own PR from master, first): it changes `_verdict` (now `_judge`, `_cuts_to_apply`), three spots in `apply_loop`, the last refusal in `start_apply_job`, `get_cuts` and the docstring, and adds `campus_island_verdict.py`. Our `note` line keeps working; check it against the new stop reasons.

Switches (session_01G7qCumJ87idXC3aNe7J4UB) will add the blocks `switches` and `interlocks` to the campus file: the merge edits the file in place and leaves blocks it does not know as they are, but "Draft again" replaces them, and nothing checks a reference to an element the merge removes.

UX (63), second answer, 22 December (3 is OK as built):

1. More than five names: "The grid checks leave out 6 units (60 MW together), because they are not in the campus file: “e” (50 MW), “d” (4 MW), “c” (3 MW), “b” (2 MW), “a” (1 MW) and 1 more. To include them, add them in the Text view, or draft the file again, which replaces your edits." Mixed: "… leave out 6 units and buses (60 MW of units), …". Only buses: "… leave out 6 buses, …". Units largest first, then buses. Up to five names keep text 5, also largest first. Branches are not in UX's answer: ask or say "elements".
2. The added line without a record ends: "… whether you had removed it on purpose. If you had, remove it again." Several in one line: "Check their data … whether you had removed them on purpose. If you had, remove them again." Test that the second removal holds (`test_a_unit_an_older_project_was_given_...` does).
4. "The grid checks did not run. The buses “far” and “mv” are joined to the rest of the campus only by the line “on”, which is not in the campus file. Add it there in the Text view, or draft the file again, which replaces your edits." One bus: "The bus “far” is joined …". Several branches: "… only by “on” and “on2”, which are not in the campus file. Add at least one of them there …", only if one is enough; otherwise "Add them there …". Under the Run button in both modes, with the one link "Campus file >".

Order of the lines to check: kept values, added, left out (text 5), the UPS line, branch in the file but open (text 4), left out because open (text 3). Its place for the balance line is not said; it stands before text 3 today.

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
