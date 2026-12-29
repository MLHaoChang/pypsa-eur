<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: issues 02 and 03 (2026-12-22)

Conditions and owner decisions: comments of issue 02. Two PRs: 02 first, then 03.

## State (eighth session, 2026-12-22)

Read this first. The survivors listed in the next section are closed (tests, or conditions without effect removed).

- `test_the_campus_run_itself_is_unchanged` did not go with #3081 alone: `enqueue_run` plans the merge, so the `hub` fixture of `test_campus_run_queue.py` stands in for that too. That file was in no list and failed as well; both pass on a trial merge with #3081.
- Reviewers: GK A2 (14) session_01G7qCukHXsgV2UEkGxhWdJd; second pass (18) session_01G7qCuo2Nt1LAKgWndJ6jns. GOs and K1 to K5 stand.
- New condition of GK GridSpine: a bus, transformer or cable that a switch or an interlock names (#3100) may not be removed by the merge. Whichever of the two PRs merges second adds the check.
- Issue 24 (branch `claude/one-connection-checks`, 66deff55; a fresh session follows): `pypsa_names` is a set of two or more link names, never beside `pypsa_name`. The same element can go from one key to the other both ways, so the merge matches on any shared name. To decide: a file with two elements, one per link, where the new draft has one that shares a name with both. Whoever lands second teaches the merge.
- Load kinds (`claude/g2-load-kinds`, session_01G7qCujKhJyNruVNoRFeUQT): a load unit gets `load_kind: {value, source: template | user}`. Source `user` (also `not_stated`, also plain text) stays as it is; `template` or no key takes the new draft's, which may be none; a kind of the draft is never written as `user`. The app writes the key in `campus_electrical_service.state_load_kinds`, after gridspine's draft, so it must be applied to the draft of `follow_solve` before `merge_campus`, or the merge takes template keys out. "Draft again" is not this merge and still replaces the file.
  - PR #3121 @f7ad25f4 has the two steps: `campus_electrical_service.site_kinds(project, nc=None)` reads `{element name: kind}` (takes the netCDF lock, so `campus_follow.plan` calls it before its own lock) and `site_facts.state_kinds(kinds, units)` writes them into a draft in memory. gridspine cannot import the app: hand `functools.partial(site_facts.state_kinds, kinds)` to `follow_solve`, which calls it on the draft's units before `merge_campus`. If 02 lands first, that session wires it in; tell it when 02 is about to merge.
- `test_campus_psse_declared_plant.py::test_a_campus_without_the_key_is_passed_as_before_whatever_the_store_holds` fails in this container on the merge base too, with the same PSS/E files; check it in CI.
- Current ids: GK GridSpine (12) session_01G7qCujzn3gxLA6b6KvCYQb; UX (68) session_01G7qCujqkKtcD8jjoJiBoJm; merge lead (7) session_01G7qCujeeqpxzhbrTjaevGt; issue 24 session_01G7qCum1zGFAQA3HZmjbogh. #3102 is with the merge lead.

## State (seventh session, 2026-12-22)

The older sections are history where they differ. No PR for 02, no OKs. The issue about the cut-off line of the Guided grid tile is 37 (34 to 36 are used by other branches) and has its own PR, #3102.

Done for 02:

- UX's two singular texts (`_no_record`), with tests and shots `block-one-old-value`, `block-one-updated-value`. An element added again stays. UX (67) accepts the texts and checks the two shots on the PR.
- A condition of GK A2 (12) to K2: a typed kind is refused when the solved hours of the unit fall below -0.001 MW (`_check_tables`, `_TAKES_POWER`), with a test. K1 to K4 are met by reading at 194a3c70. The PR body lists who reads the kind; K5's own mutant must be caught.
- `prepush.sh` ran at ae4f00ae: only `ruff` failed (two files, formatted in b3f446e8); mapped backend and random order were cut off at 600 s without a failure; the rest passed.
- Test files: `tests-02.txt`, run on 56cb4fe9. One failure, `test_campus_island_tuning.py::test_the_campus_run_itself_is_unchanged`: its network file is a stand-in that #3081's solve check refuses. #3081's newer head has the fix (3f8b18a8, the `hub` fixture of `test_campus_run_queue.py`), so it comes with the master merge; check it then. The files not in the list are open.

Mutants on `campus_merge.py` (474): shard 0 of 3 had 88 of its 158 done, 18 survived. Nothing done for shards 1 and 2, `campus_follow.py`, `campus_island_cuts.py`, `campus_island_tuning.py`. The driver is in `mutant-driver.md`. Survivors, with what closes them:

- `_same`: the `_MISSING` branch (equivalent: `a == b` gives the same, so the branch can go); `and` to `or` for numbers, dicts and lists, `if False` for lists, `len(a) == len(b) and all(...)` to `or`. One table test of `_same`: number against text, dict against list, list against number, lists of other lengths, list against tuple, numbers in a list that differ by 1e-12.
- `_untouched`, `if base is None`: a unit that is in the file and the project but not in the record, with another kind in each. It must be refused by name, not crash.
- `_app_grid`: a typical grid level with source datasheet is not the app's; one whose lowest level differs from the highest is not either (`_same(sk, low)`).
- `_under_kind`: drop of `_same(target["p_mw"], ...)`: a typed MW with an MVA that fits its power factor.
- `_app_rating`: `or` to `and` of the two ways to the MVA, and the last `return False`. `_app_trafo`: `return False` for a size that is not standard. `is_typical_tie`: only the tags checked, not the values.
- `_check_splits`, `if name not in have or ...` to `if False`; `_follow_lists`, `f == "ride_through_storage" and not have` to `not have`; the UPS note, `f == "it_load"` dropped; `_counts_as_closed`, `out["pcc"]["bus"] in _ends(el)` dropped (a tie elsewhere while the connection is normally open). Not looked at yet: test each, or argue it.

To do for 02, in this order:

1. The survivors above, then the other mutants, in several worktrees.
2. The test files that are missing in `tests-02.txt`, and `test_campus_merge.py` again.
3. One master merge after #3074, #3075, #3064, #3081 and #3095. Check the `note` line of the cuts loop against #3095's stop reasons. All affected files again, `prepush.sh`, then the PR. Ask GK GridSpine whether a split helps when it is over about 1,500 changed lines without tests and pictures.
4. Send the PR number to the issue 24 builder, session_01G7qCunskTsBHj8PDsvG9BA (it knows the functions to change for `pypsa_names`), and to the #3074/#3075 session.

Reviewers: GK A2 (12) session_01G7qCunKsZWuLXi6atkwAr8; GK GridSpine (10) session_01G7qCukigTbf5qMiHJFbkrA (the GO for 02, then 03, stands); UX (67) session_01G7qCujmycTjSmrzEcewJDk; second pass (16) session_01G7qCumiRrvodJQyEsPM9MB; Security as in `docs/agents/coordinator.md`.

Shots: the API needs `PYPSAGUI_APP_DATA_DIR=/tmp/shots-02/app`, and `seed.py` needs `services.app_secrets.bootstrap_environment()` called first. The page must run on port 5173 (the API refuses another origin). Each project needs `ce.run(project, {"k": 1, "invest": False})` before its block shows.

03: nothing built. Its code to start from is in the tree of f5c62aaf (`git show f5c62aaf:gridspine/producers/campus_merge.py`: `_merge_block`, `_merge_island`, `_legacy_block`); the rest of the plan is in the next section and under "03".

## State (sixth session, 2026-12-22)

Read this first; the fifth session's section below is history where the two differ. No PR, no OKs. 02 goes before issue 24 (`claude/one-connection-checks`), whose builder agreed to teach the merge `pypsa_names` (one cable or transformer for several Links, only under `cables` and `transformers`).

Built this session:

- UX's changes to the texts A to J: singular forms, "and 1 more", unit kinds in the app's words (`KIND_WORDS`). UX (66) confirmed that the GO stands and was sent the new shots; no verdict on them yet.
- K1 to K5 (issue 02, last section). `_same_hours` allows a typed kind only where one table of the project holds both kinds and neither is a load, UPS or battery: in effect solar, wind and genset among themselves, and fuel cell with genset. Everything else is refused by name, so a battery is never read as another kind and K2's charging case cannot arise. `_under_kind` gives a kept unit only its bus and size; `_check_tables` refuses a kind that the unit's own table cannot hold (a genset Link typed as solar).
- All 14 shots again, five of them new. `seed.py` finds its own checkout. The projects need a campus run before the blocks show (`ce.run(project, {"k": 1, "invest": False})`), and the `cuts` job needs a small temporary page `src/cuts.tmp.html` that renders `CampusIslandCutsSection` in `#frame`.

Tests:

- `test_campus_merge.py` on this code: 91 of 92 passed in one run; the last (`test_a_genset_of_a_link_cannot_be_typed_as_solar`) failed on its own test data, was corrected and passed alone.
- On e88fa244, before K2 to K4: 42 of 145 affected files ran, none failed. Among them `test_saved_solve_gates.py`, `test_campus_follow.py`, `test_control_strategy_service.py`, `test_campus_rated_mva.py`, `test_campus_du_draft.py`, `test_campus_island_cuts.py` and `test_campus_island_cuts_e2e.py`. `test_campus_electrical_service.py` had not finished. All need a run on the final code.
- Not run: `prepush.sh`, any mutant. Mutants on the changed lines at 77ca82bb: `campus_merge.py` 438, `campus_follow.py` 264, `campus_island_cuts.py` 6, `campus_island_tuning.py` 5. Split them over several worktrees; `test_campus_merge.py` takes about 45 s, and seven slow tests of `test_campus_follow.py` take most of its time.

UX (66), after this section was written: "And 1 more unit is also ..." and the unit kinds are fine as built. The two singular texts of the first run without a record are built (`_no_record`), each with a test and a shot (`block-one-old-value`, `block-one-updated-value`); a removed bus or branch is named with its word ("the cable “on”"). An element added again stays at the next runs (`test_a_unit_removed_without_a_record_stays_once_the_user_adds_it_again`).

GK A2 is now (12), session_01G7qCunKsZWuLXi6atkwAr8: K1 to K5 stand.

To do for 02, in this order:

0. UX's correction above: done.
1. Every file of `prepush.sh --plan` and `tests/gridspine/test_campus_*.py` in parallel, then the mutants with K5's own one, then `prepush.sh`.
2. Tell GK A2 how K2 to K4 are built (above) and list in the PR body who reads the kind. Open point for 03: the island tables take the kind from the island settings, the events take it from the campus file.
3. One master merge after #3074, #3075, #3064, #3081 and #3095 (the cuts-loop fix: `_judge` for `_verdict`, `_cuts_to_apply`, `apply_loop`, `start_apply_job`, `get_cuts`). Check the `note` line against its new stop reasons. Then the PR.

03: nothing built. Plan: the run's merge also follows the island blocks (`_merge_block`, `_merge_island`, `_legacy_block` in f5c62aaf), and `_write_island` merges the same blocks into the campus file through `write_island_files`. `_attach_island` in `producers/campus.py` makes the blocks and needs the network only for the known names. A record without an island block for a unit means "not known", not "typed".

Seen, not changed: on the Guided tile the line "checks pass · 2 without a limit · 1 not checked" runs out of its card. Issue 37, a PR of its own (`claude/guided-grid-tile-count-37`).

## State (fifth session, 2026-12-22)

No PR yet for 02. The branch holds master 3ec1ec89 plus the heads of #3074, #3075, #3064 and #3081, all still open. Verdict: GK A2 (10), session_01G7qCuiTQdyXcnwu6zvHd6u (taken from the session list, it has not confirmed). UX (64), session_01G7qCuiSTqehPvM8WzCxDBb; Security (14), session_01G7qCuiPp6L8uoeexymAxFr; second pass (13), session_01G7qCuke7dA6VAMsKM68PT5.

Two messages are out and not answered:

- GK A2 (10): a typed unit kind. Built as recommended: kept and named ("the kind of ... is ..."), and refused when the project's kind changed too or when there is no record. If GK rules "refuse", take `kind` out of `PROJECT_FIELDS` and drop the `was.get("kind")` line in `merge_campus`.
- UX (64): the texts A to J, built as sent. They are in `campus_follow._lines` and the functions above it, and `restText` in `CampusFollowLines.tsx`.

The 11 findings of the spec review, all built, each with a test:

1. `_well_formed` checks the shape the merge reads (`pcc.bus`, the two id lists); `test_no_record_ends_in_a_server_error` replaces each node of a record by junk.
2. A file is `by_hand` when no unit has a drafted rating (`written_by_hand`), kept in the record as `by_hand`. It follows no layout, and a project that cannot be drafted leaves it as it is, with a line (`not_compared`); nothing in it is updated either (before, a standard transformer was). A unit the user drew in shares stays, unless the app had split it.
3. `write_island_files` puts what it changed into the record (`record_island_edit`, `follow_island_edit`).
4. See the GK question.
5. `refresh_ratings` is gone: `ce.run` writes the campus file with its study's results, or neither, and gives the cuts loop the list (`changes`). An edit during a trial no longer stops the loop with a 409; the run says so and reads out of date.
6. An unreadable record is always told; the backup is named whenever one is written.
7. An empty section (`cables:` with nothing) takes a new branch, and stays as written when nothing is added.
8. `write_island_files` holds the sidecar's lock, then the campus file's, and refuses (409) when either changed.
9. Loads, buses and branches have their own words, and a kept load is not in the cuts loop's list; the tile counts values and removed elements apart.
10. The first run without a record lists every value.
11. Also found: the line "is drawn as several elements" was never shown. Fixed.

UX's second answer (three texts, the order of the lines) is built too.

Tests: `test_campus_merge.py` 79 passed, before `ruff --fix` and `ruff format` of the two files, not run since. `test_campus_follow.py`, `test_campus_du_draft.py`, `test_control_strategy_service.py`: the failures of the full run were fixed and the affected tests run again without a failure. `test_campus_island_cuts.py`, `test_campus_rated_mva.py`, `test_campus_island_tuning_apply.py` had no failure listed. `tsc` and `CampusFollowLines.test.tsx` pass. Not run: `test_saved_solve_gates.py` (changed), every other backend file of `prepush.sh --plan`, `test_campus_island_cuts_e2e.py`, `prepush.sh`.

To do for 02, in this order:

1. The runs named above, in parallel processes, output in files.
2. Mutants on `campus_merge.py` (all again, the lines moved), `campus_follow.py`, `campus_island_cuts.py`, `campus_island_tuning.py` (`write_island_files`). Earlier survivors, to test or argue: in `_same` the branches for lists, for dicts and for `_MISSING` (`if False`), `if base is None` in `_untouched`, `if name is None` in `_key`, and in `_app_rating`, `_app_trafo` and `_app_grid` the first checks.
3. Shots: `shots-02/seed.py` and `shoot.mjs` against a local backend. The texts changed, so all again, plus text 1 with six units and refusal 4 in both modes.
4. Answers of GK and UX. Then merge master once, when the four PRs and the cuts-loop PR (session_01G7qCunoPXQjJUC2SuyW7QU) have landed; open the PR before that if the rest is ready.
5. Switches (session_01G7qCuk3E9iPVGXdVfbuZbH, slice 2): removing an element that a switch or interlock names must be refused or named, and "Draft again" refuses by name there. Nothing built for it here.
6. Another branch, `claude/one-connection-checks`, changes the `producers.campus` import, `prepare_campus` and `planning_campus` in `campus_study.py`; ours changes the `campus_merge` import and `follow_project` there.

Changed expectations to name in the PR: `test_campus_rated_mva.py` (a typed MVA is kept, was replaced), `test_campus_island_cuts_e2e.py::test_a_typed_size_keeps_the_loop...` (was "without the refresh"), `test_bundle_campus.py` (three more files), stubs with `may_write` in `test_campus_island_cuts.py` and `..._viewer_role.py`; `refresh_ratings` replaced by the test helper `refresh` in `test_campus_island_cuts.py`, `test_campus_rated_mva.py` and `test_campus_du_draft.py` (the refusals now start "The grid checks did not run."), and by `ce.run` in `test_saved_solve_gates.py`, where the "refresh" case of the save-in-between test went; `test_control_strategy_service.py` (the sidecar must exist). Also name there: GK A2's rulings, that writing the file drops its YAML comments, and the size (about 2,300 lines with tests, 03 split off).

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

## State on 29 December (paused by the owner, USAGE-PRIO-1; go on after 4 January, 17:00Z)

Branch `claude/gridspine-coherence-02-wip` (the same commits are on `claude/gridspine-coherence-02-03-campus-follows-solve`). Master 21fe9b3ec3 is merged. No PR, no reviews asked.

Built with the merge, rules in the docstring of `gridspine/producers/campus_merge.py`: one lock for the campus file (`ce.campus_file_lock`), source tags that a draft writes are no change, `pypsa_names`, switches and interlocks, load kinds (a load in the file keeps its kind and its default power factor), a typed unit the solve does not build stays (`not_built`).

Faults found in my merge by two reviews and the end-to-end test, all fixed in 88fd5c6ee0, each with a test in `test_campus_merge.py` or `test_campus_follow.py` unless named:

1. A typed power factor under the app's tag went into the record and was lost at a later merge.
2. A unit left out or removed came back after a solve that did not build it (M4, CAMPUS-NEW-UNIT-1 and -2). `merge_campus` now takes the project's names.
3. One name for a load and a generator blocked every run; a line and a link of one name counted as one element drawn twice.
4. A file written by hand got fields that it lacked, and could then be refused.
5. Two links that became one connection: the sentence said the project no longer had the second.
6. A record with a misshapen `pypsa_names` raised a TypeError.
7. A refused cuts trial put the campus file back outside its lock. It now puts back the cuts only. No test of its own.
8. `control_strategy._plan` had lost master's bounded reading of the campus file. No test of its own.
9. `_idle_growth` failed with a KeyError on a kept size; `test_campus_island_cuts_e2e.py` shows it and has not run since the fix.

Left, in this order:

1. Run the files in `tests-02-files.txt`, one process each, on a tree that nobody edits. On 88fd5c6ee0 only `test_campus_merge`, `test_switches_campus`, `test_campus_follow`, `test_campus_island_cuts`, `..._viewer_role` and `test_bundle_campus` have passed. The frontend campus tests passed on a4bd637188, and `tsc` on 88fd5c6ee0.
2. Mutants on `campus_merge.py`, `campus_follow.py`, `campus_island_cuts.py`, `campus_island_sync.py` (`units_came`), `campus_island_tuning.py`. None has run since the merge. K5's mutant is one of them.
3. Merge master again (#3468 changes the cuts module). Whoever lands second stamps `found_for["campus"]` again for what the campus file takes from a solve, as `_restamp_campus` does in #3468.
4. `scripts/coord/prepush.sh`, then the PR. Its text is `pr-body-02-draft.md`; add the survivors, the faults' numbers are not needed there. The PR is over 1,500 lines, most of it tests: say so.
5. Reviews: GK A2, GK GridSpine, second pass, Security, UX. One question for GK A2: after the first run on a file written by hand the draft becomes its record, so a value there that equals the draft and has no source of the user's follows later solves, always named. Rule 4 and case c speak only of the run without a record. Is that intended?
6. The PR's number to issue 24, the load-kinds session and the value-sources session.

Open and small: the fix link of a refusal stands on its own line under it in Expert and Guided (review-ux #1193 wants it on the refusal's line). A base of the island settings that is still waiting after a failed transfer is brought up only for units that came with the solve.

03 has not started. Most of it is on master (`campus_island_sync`), so its plan must be cut anew first.
