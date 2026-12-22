<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: #3099, connection schedule on a sized link (E8-11, E8-12)

Delete this file before the PR merges.

**Order.** Merges after #3080 (its 7ac3a340 is merged in) and the sizing-loop PR #3096 (its 213294de is in). Read this PR's own change with `git diff $(git merge-tree --write-tree 213294de 7ac3a340) HEAD`; once they are on master, merge master.

**Reviewers** (they rotate often; check with `list_sessions`): GK A2 (12) session_01G7qCunKsZWuLXi6atkwAr8, second pass (15) session_01G7qCumFoxMknDZ4qG1YRyL, UX (66) session_01G7qCuo5vSsVxFTLKPHe9qg. All were asked at 0b6d87f0. No OK yet. Second pass (15) reads the PR now and may comment on it before you start; it gives its verdict on the final head only. UX NOT OK @0b6d87f0: PR comment 7952070947.

## Done after 0b6d87f0, in this commit

- A sized link with a schedule and `active` False made the solve fail ("not all values found in index 'name'"). Fixed, tested.
- A run solved in windows gave the schedule's shadow price for the last window and 0 elsewhere. It gives none now, as for a fixed link. Tested.
- From the standards review: the list of solve calls is keyed by file and function and sees aliases (`solve_refs`, shared with `test_link_port_frames`); the reserve-margin reason has no field names; "meets · builds 30 MW"; `limit_rows` folded into `schedule_rows`.
- Tests run on it: `test_lever_import_cap_sized_link` (all), 13 of `test_energization_extendable`, the panel's vitest file. `test_link_port_frames`: its guard tests. Not run: prepush, everything else.

## Left

1. **UX asks 1 to 5** and the pictures (comment 7952070947). Ask 1 is a wrong statement: a cap above a sized link's largest size is not "not permitted". Asks 2 and 3 replace the wording of this commit ("builds 30 MW", the refusals). Places: `levers.py` (`_solved_size_note`, `_refuse_cap_by_name`, `_margin_refusal`, `rated_words`), `load_shape._limit_words`, `plausibility._links` and `_link_overload`, `EhReferenceDesignPanel.tsx` `leverNote`. Their tests pin the present words. Tell UX before the push if a sentence is wrong for a case.
2. **UX question: old records.** Checked: a flat project's stored RAM record and mix figure, worked out before this change, still read as current when it has a schedule. #3080 solved the same for staged projects: `record.ALL_PERIODS_CODE`, `NetworkProbe.staged`, `mix.ALL_PERIODS_FIGURE`, `option_ranking._is_all_periods_figure`, `reports/chapters.py:871`, `routers/reports.py:_staged`, `stageChain.tsx` `becauseWords`. Proposal: a mark on new records of a flat network with a schedule, and a cause of its own for records without it, whose words name the app update. UX (66) gives the words, in the form of `becauseWords`: "an app update corrected the availability, which left out the connection schedule". It is its own code in `stale_because`, never `network`, only for a project with a schedule whose record is from before this change. UX needs one picture of it. The FMECA route works its table out on each request, so I expect no stored figure there; not checked further.
3. **Question for GK A2, not asked yet.** `site_peak._own_mw` (peak check, headroom, `smoothing.py:204`) and `eh_readiness._import_firm_mw` read the entered `p_nom` of a link the solve sizes, with or without a schedule. Entered 0, solved 30, schedule 30 gives 0 MW, and by reading, `grid_readiness` then says the connection "is normally open". Condition 1 names headroom. I recommend its own issue (E8-15), since it is wrong without a schedule too; the other way is the solved size in `_own_mw`.
4. `cfe_constraint.max_matched_mwh` takes the schedule for fixed links too: add it to E8-12's list and the release note.
5. Set `Status: done (#3099)` on E8-11, E8-12 and `gridspine-coherence-2026-12-22/issues/25` (with its boxes).
6. **Affected tests:** 634 files, 4 done, all passed (`.scratch/claude-schedule-limits-extendable-link/affected-tests.txt`); stopped. Start again on the final code.
7. **Mutants:** `plausibility.py` 10 of 26 seen, 10 killed. Others not run: `load_shape`, `levers`, `rbd`, `energization`, `contingency_dispatch`, `cfe_constraint`, `site_import_calculations`, `process_uc`, `objective`. Run them in a separate worktree. For this PR's lines only, use a base commit made from the merge tree above.
8. mp-code-review is done (both axes); points 3 to 5 come from it. Not taken: the repeated row in `contingency_dispatch.add_rows` and `levers._refused_option`, the ten arguments of `_link_overload`.
9. prepush, one push, PR body (Tested, mutants, `cfe_constraint` for fixed links, the session id), then ask for the OKs on that head. Then `ready for batch <full sha>` to the merge lead.
10. **Second pass (15), ask 2 @0b6d87f0, not built.** `levers._refuse_cap_by_name` refuses the 0 MW cap for a link with a minimum size, though that cap closes the link by `p_max_pu` and keeps its size. With `p_nom` = `p_nom_min` = 40 and the default caps 0, 25, 50, both 0 and 25 are refused and the section reads "not established". Skip the refusal for a cap of 0 or less; also check a set capacity and size limits per period. Test: cap 0 with a minimum size, cost checked. Its figures on the test network: 78,840,000 EUR a year (entered 40), 80,840,000 (entered 0, minimum 40). Tell GK A2, since its condition 7 refuses a minimum size above the cap. Ask 1 (rolling shadow price) is the fix in b7f8646d; its case, `p_nom` 80 with a flat 30 MW schedule, is not a test of its own.
