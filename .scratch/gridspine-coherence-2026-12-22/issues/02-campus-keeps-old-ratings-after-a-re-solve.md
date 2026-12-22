<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 After a re-solve the campus study keeps the old ratings and reads fresh

Status: ready-for-agent
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/B/test_b1.py`
Related: `.scratch/dc-template-review-2026-11-24/issues/28` (wording only)

## What

"Run the grid checks" drafts the campus file only when none exists, so a later run combines old MVA with the new dispatch. After doubling one genset and adding a 30 MW genset and a 25 MW battery, neither new unit was in the study and `stale` was False. Fault level at the IT bus was 17.7 kA against 25.4 kA in a fresh draft (medium-voltage bus 9.4 against 16.3 kA), so switchgear can be chosen too small. Up to 9.8 MW of the hourly balance was missing.

## Fix and acceptance

`services/campus_island_cuts.py:184` (`refresh_ratings`) already does the refresh, but only the island-cuts loop calls it. At run, compare the campus units and ratings with the network. Refresh the ones that were drafted; keep a rating the user typed and name the difference; refuse when a built unit is missing.

- [ ] The re-solved case gives the redrafted fault levels, or is refused naming the units
- [ ] A user's own edits to the campus file survive
- [ ] The hourly balance closes, or the run says by how much it does not

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/drivers/campus_study.py:352`, `services/campus_electrical_service.py`, `services/campus_island_cuts.py`

## Comments

From issue 12, 2026-12-22: the draft now states the hourly balance in its notes (`_balance_note` in `gridspine/producers/campus.py`). That line is not renewed after a re-solve; the run-time balance this issue asks for can call the same function.

Plan review, 2026-12-22 (gatekeeper GK A2 (4): GO with conditions; applies to 02 and 03). Owner, same day:

- CAMPUS-NEW-UNIT-1: a unit the solve built that the campus file lacks is added with the draft's typical data and listed by name as assumed. Refused, by name, when its bus is not in the file or the user had deleted it.
- CAMPUS-RATING-1: the frequency-cuts loop keeps a typed rating too and names the difference; when a trial keeps failing because of it, the message says so. Replaces the 2026-10-14 choice; the comment at `RATING_FIELDS` must change.

Answers: Q1 the refresh covers everything the draft derives, not only unit sizes. Q2 a value typed in the campus YAML is kept and named, not written back to the island settings, but only with R2. Q3 projects without a record: yes, with R7.

- R1. Three-way merge of record, campus file and new draft, over everything drafted: also the PCC's sk and rx, a line's r, x, c and length, and a changed bus, voltage, kind or end. Match by `pypsa_name` (plus share), never by id. `f_hz` stays the file's and is passed to the draft. A branch or bus that is new, gone or at 0 MW is refused or named like a unit, also when its removal cuts off a bus or something still refers to it. An element the app removes leaves the record too.
- R2 (03). One run uses one value per island field: the island tables are computed from the settings with the kept campus values laid over them, in memory. Test: battery droop 2 % typed, 4 % in the settings; the tables' gain and the event both use 2 %.
- R3. Values that belong together are kept or followed together: p_mw with s_mva; a transformer's sn, vk, vkr, pfe, i0. A typed k_sc, rx_sc or xd_pp stays while p follows, and is named when the MVA moved.
- R4. A kept rating below the solved dispatch: the run states the number of hours and the largest excess. Kept values and this line are stored with the run and shown wherever its verdicts are printed (panel, chat, report, compliance pack).
- R5a. One lock for the campus file that every writer takes (save, draft, tuning, control strategy, `_write_island`, the run). A second lock, always after the sidecar's; state the order against the run's lock. Atomic write. Test an edit landing between check and write.
- R5b. `campus_input.yaml` is in `solve_capture.sidecars()`: a queued captured solve would be thrown away as `inputs_changed` when a run writes the file. Compare only its `f_hz` there, as `front_runner.study_basis` does; test it.
- R5c. Before the write, ask again whether the requester may write the project, as `apply_loop` does; a refusal leaves the file as it was.
- R5d. `apply_loop` still gets the list of what was refreshed, and its restore of a refused trial still works.
- R6 (03). The island pin is a `Pin` in `_stale`; no settings file is its own value, an unreadable one is stale; hash the validated settings, not the bytes. With `island_constraints` on, a form, chat or preset edit also says the hub needs a new solve, through `record_applied`'s `hub_resolve_needed`; if too much for the PR, open an issue and name it in the body.
- R7. No record: (a) accept both the old constants (0.95, 0.8) and the block's stated power factor; (b) a transformer is the app's only at a standard size with the draft's vk, vkr, pfe, all assumed; say what is compared for cables; (c) the first run says there was no record, lists each value taken as the app's with both numbers and names the backup file, which is never overwritten; (d) an unreadable or misshapen record counts as none, and the run says so.
- R8. A layout changed since the draft (`dc_layout_drafted.json` against the project's now) is refused with "draft it again", even when the shares match.
- R9. Put the record, `run/island_used.json` and the backup in `project_contents.py`, with a reason for each path that leaves them out. The record and the island pin travel in the bundle.
- R10 (03). The island edit tools' read-back, effect map and edit card say that the campus file changes too.
- Tests besides those: the merge as a table; solve B then back to A gives A's file; a second run writes nothing and reads fresh; `test_campus_du_draft.py` and `test_campus_island_cuts.py` pass, each changed expectation named in the PR body; surviving mutants argued per entry point.
- Order: merge after #3074, #3075, #3064, #3081. Needs a second pass, security (new file from imported bundles; the run writes a user file) and UX. Past about 1,500 changed lines, split off 03.

### GK A2 (5), 22 December: answers to the two open questions

Ruled on 216f8fca with small networks through `follow_solve` and `merge_campus`; not a review of the branch. R1-R10 stand. The PR needs GK, second pass, Security and UX.

**Q1, a newly built normally open tie: leave it out of the campus file and name it; the run goes on.** An absent branch behaves like an open one in the load flow and the fault levels; a refusal would leave adding the tie as closed as the only way on. Replaces "exactly as the draft draws it" for such ties.

- T1. The rule covers every new branch that never conducts, not only one between the same two buses as another branch. Today an open coupler between two busbars with their own transformers is added as a closed cable with only an "added" note, which closes a ring.
- T2. Exception: a tie at the PCC when the merged file says `pcc.tie_normally_open` goes in as drafted. Today a second open tie beside a first one at an open PCC is refused with "the checks would count it as closed", which is untrue there (the fresh draft gives 70 MW for the two).
- T3. The record does not hold a tie that was left out; otherwise the next run reads it as deleted by the user. Test: a second run writes nothing and says the same line; once the tie conducts, it is added.
- T4. A branch already in the file that the new solve opens stays, but the run says that the checks count it as closed (today: no note).
- T5. The line says that the tie is left out because it is normally open, and that the checks do not cover the site with it closed. UX sees both texts.
- T6. Removing a closed branch and leaving out the open one that replaces it can cut off a bus: refused by name (R1).
- T7. Separate issue and PR for `draft_campus`: such ties are left out and listed, same PCC exception, plus a bus that only an open tie reaches and the files drafted before.

**Q2, island data in 02: OK as built, with two fixes.**

- L1. When the only battery in `ride_through_storage` goes, the merge ends in "campus.island.ride_through_storage must be a non-empty list of names, got []". No battery left in the campus: drop the field, as a fresh draft does. Other batteries remain: refuse by name, because a missing field means every battery. Test both.
- L2. A battery that becomes a UPS under the same name stays in the list, and the run ends in "names ['BESS'], which are not bess units". For these lists a unit that changed kind counts as removed and added.

**`p_connection_mw` and `tie_normally_open` apart: OK** (read, not run). The kept connection capacity is still named when the draft gives another figure.

### GK A2 (6), 22 December: files with fewer elements than the project

R1-R10, T1-T7 and L1-L2 stand. The verdict on the PRs of 02 and 03 comes from GK A2.

1. A record exists; the element is in the record but not in the file: the user deleted it. The run is refused, by name.
2. A record exists; the element is neither in the record nor in its `left_out` list: it is new. Added and named as assumed, or refused when its bus is not in the file.
3. No record, and the file is recognisably the app's draft: a missing unit whose bus is in the file is added and named. A missing bus, and any unit or branch on it, is left out and named.
4. No record, and nothing in the file is recognisably the app's: everything missing is left out and named; nothing is added.
5. What 3 and 4 leave out goes into the record as a list of names (`left_out`), apart from its elements. Later runs leave it out again and say the same line, until the user adds it to the file. The normally open ties of T3 are not in that list, so a tie is added once it conducts.

- M1. "Recognisably the app's draft" needs at least one unit that `legacy_record` recognises by its whole rated group and its assumed tags. A standard transformer or a typical tie alone doesn't count: a hand-written file can hold one. Test exactly that file: it falls under 4 and nothing is added.
- M2. The line for a unit added under 3 says that the file had no record, so the app can't tell whether it was removed on purpose.
- M3. A refusal under 1 names both ways on: put the unit back, or draft the file again. Someone who removed a unit before the record existed gets it back once (3), removes it again, and then every run is refused (1). GK A2 recommends to leave such a unit out and name it; that departs from CAMPUS-NEW-UNIT-1, so the question went to the owner. Owner, same day, CAMPUS-NEW-UNIT-2: in a project from before the app kept a record, a unit the user removes again is left out and named at every run, in the report and in the compliance pack. Projects with a record keep the rule: refused by name.
- M4. A name goes out of `left_out` when the file has the element or the project no longer does. A branch or unit that hangs on a left-out bus is in the list by its own name.
- M5. The run names each left-out unit with its solved size, and the line is shown wherever the run's verdicts are (as R4: panel, chat, report, compliance pack).
- M6. `left_out` comes from a file in the project, so a misshapen one counts as no record (R7d). A name in it that matches nothing is ignored.
- Tests: each of 1 to 5; a second run writes nothing and says the same; under 4, a unit that a later solve adds follows 2.

GK A2 (6), same day, on three cases the rules do not cover (GK A2 (7) reviews the PR):

- a. No record, the file is a draft, and a branch between two of its buses is missing: added like a unit, with M2 and its assumed rating; beside a branch the project does not know: left out and named. A normally open one follows T1.
- b. A new UPS whose loads are all left out: without a record left out too, with a record refused. When some of its loads are in the file, the line names those it does not protect.
- c. A bus that only a left-out branch still reaches: refused, with a record and for a draft. Under rule 4 nothing is added or removed, so a file that runs today is never refused; a test shows it.
- M5. Five names and "and N more" on the panel and in the chat's sentence, units by size, with the total number and the total MW. The report and the compliance pack list every element; the full list is stored with the run and is in the chat tool's data.

### GK A2 (10), 22 December: a typed unit kind (K1 to K5)

Kept and named, with these limits. R1-R10, T1-T7, L1-L2, M1-M6 and the five cases stand.

- K1. Only with a record in which the kind differs from the file while record and new draft agree. New draft equals the file's kind: nothing to name. Record, file and draft all different: refused, by name, with both ways on. No record: refused (except a file written by hand).
- K2. Refused when the change turns consumption into production or back: `load` or `ups` against any other kind. Also a kept kind other than `bess` when the solved hours of that unit hold charging values.
- K3. The unit has the fields of the kept kind: a field of the new draft that this kind does not allow is dropped. Short-circuit data, power factor and `island` are the file's; `s_mva` is the solved MW over the power factor of the file's unit.
- K4. Lists made by kind (`ride_through_storage`, `it_load`) go by the kind in the file; the last-battery rule of L1 counts file kinds.
- K5. One test per limit, and: a second run writes nothing and says the same; the hourly balance is the same before and after; the solved MW still follows. Mutant: drop the condition that the draft's kind did not change.

GK A2 (11) wrote K3 and K4 out further from (10)'s short form: a unit typed `bess` or `ups` without an energy in the project is refused or named, never given an assumed energy; the PR body lists every reader of the kind.
