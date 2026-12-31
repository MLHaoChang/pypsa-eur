# SWeBDojd: Build, small fixes (5)

State 31 Dec 2026, 11:05Z. The session closes (wrap-up of 31 December); nothing here is worked on after it. Session `session_01G7qCunhfVJssgNSWeBDojd`.

## Tasks and PRs

#3383 goes to `session_01G7qCuivkC63sLKhvoffYqe`, everything else here to `session_01G7qCunEoU4EQ21Nzw9RPkd`.

- **#3383** (E3-14, build years of campus cables), branch `claude/campus-build-years`,
  head `74738c125a201988a49896d5270737a2e77ce0f5`, base `master`. Planned for batch 88.
  OK at this head: GK GridSpine, Security, UX. Asked: second pass (18).
  GitHub shows a conflict with master; `git merge-tree` of 20b89ef806 and this head has none.
  #3224 and #3606 build on it.
- **#3639** (a stopped run ends its solve at once), branch `claude/stop-ends-solve`, head
  `f7fb0d3d86f43c26470b4b423d3e8b6b0ea4b713`. OK: Security, GK A. Named ready to the merge lead at 10:57Z.
- **#3643** (a failed study stage always says why), branch `claude/study-stage-reason`, head
  `d4ab2b1d0779bfd4417600256fae5c4ad0ea3711`. OK: Security. Asked: GK app (9).
- **#3651** (very large workbooks are refused sooner), branch `claude/workbook-size`, head
  `58377f51e06ddfacbbc9317bae2bda203d95de26`. OK: Security, second pass (17). Asked: GK app (9).
- **#3671** (the figures of a saved run are checked before they are shown), branch `claude/saved-run-figures`, head
  `056cbd188e516855fe18f46a4b37b6dff7e6e7b5`. Asked: Security, GK app (9).
- Two more small PRs, `claude/imported-files-check` and `claude/network-values-check`, open once their tests pass.
- #3447, #3401 and #3455 belong to other sessions since 31 Dec 02:50Z.

## Done

Merged: #3090 #3104 #3110 #3132 #3175 #3207 #3210 #3240 #3330 #3340 #3341 #3342 #3346 #3349 #3360 #3362 #3371 #3374
#3431 #3443 #3444 #3454 #3458 #3472 #3496 #3516 #3528 #3532 #3537.

## Not in a PR

- Branch `claude/stop-ends-solve-wip` (a421a14e876677b40bd230bdab7d4664c4d31a01): #3639 and two small commits, for its
  next needed push or a small PR after it: limits of more than 24 days, and the docstring sentence GK A asked for.
  `test_stop_ends_solve.py` passes there.

## Next step

#3383: wait for second pass (18) and batch 88; fix what the batch finds. Then, in the coordinator's order:

1. Plants of several modules (after #3537):
   - a plant with tight ramp, start and stop limits together can end without a plan (168 h site, ramp 12 %, start and
     stop 50 %);
   - the integer variables status/start_up/shut_down have no upper bound, and the `at_most` limits reach only stage 1:
     take them to stages 2 and 3 and to the other on/off solves;
   - a log line when the middle solve starts;
   - `module_stages.plan_caveat` also for plants built as a link whose plan ends at the time limit, then the sentence on
     the time limit in the guide `reliability.losses_to_cover.md`;
   - tests: a ramp limit given hour by hour (`scuc.py`), the row "least" in `module_shares.groups`.
2. Energy flows (after #3431): a battery or store that is not cyclic, with starting energy and a standing loss, is still
   refused (`energy_flows.py`, `_pass_through`). Tests for both, and for the starts of later periods.
3. The check with a second solve, from branch `claude/second-solve` (0cbd59cc49): read it, don't merge its history.
   GK A wants it; its nine conditions are met there except for a full test run. The page may say only that the second
   solve found no contradiction, never that the plan is proven.
4. #3374, UX wish: when the solved project file can't be read, say "Out of date: the years in service in this campus run
   could not be compared with the solve."
5. Small: `campus_bundle.py` `_dispatch_point` to GK GridSpine; `doc/release-notes.d/island-check-every-hour.md` says 70
   of 168 hours, it is 66 now;
   #3352 is in master: one test for a stage that fails with such a reason.

## Measurements and local tests for #3383

`python -m pytest <file>`, one process per file:

- 74738c125a: `test_template_names_in_engines.py`, `test_investment_case_tripwires.py`: 42 passed.
- 98a81e0170: 119 gridspine files, 5,701 passed.
- e337845576: 12 backend files, 1,246 passed; `scripts/coord/prepush.sh` passes (mapped backend tests cut at its limit).
- 6b8e08256f: 64 mapped backend files, 3,187 passed.

## Files that the open PRs change

`services/highs_worker.py`, `services/solver/own_process.py` (#3639), `services/study_chain/record.py` (#3643), and
those of #3383, above all `gridspine/static/branch_years.py` and `gridspine/producers/service_years.py`.
