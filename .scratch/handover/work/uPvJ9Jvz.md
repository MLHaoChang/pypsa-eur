# Wave 3a builder (switchgear bays and campus cost stack)

Role: builder, took over six resting PRs. Session: session_01G7qCuo5UfndinHuPvJ9Jvz. Written 31 December, 07:57Z; table updated 10:25Z.

## PRs, in landing order (one stack, each merged into the next)

| PR | Branch | Head on GitHub | State |
|---|---|---|---|
| #3224 | claude/campus-bays | d82df88950985aa3f9e49b067be529c923ae0859 | Reported ready; all five verdicts on this head. The merge lead takes it after #3383. Nothing more is pushed. |
| #3256 | claude/campus-bay-price | c40c06d6c93ce115b544417f19d97cb66ec8d894 | As #3224. |
| #3272 | claude/campus-not-costed | be7d20923467d1c05f887734756f7b174bbb7cd2 | GK, finance OK on this head; UX on cbcac7aa; second pass and Security asked. The merge lead wants one join with #3617 @f354a821: it is made and stands on `claude/campus-not-costed-wip` (4455d5ca). Push it to the PR only when the merge lead says; then all tests, pre-push, five renewals. |
| #3336 | claude/standing-boards | see GitHub | Local work on `claude/standing-boards-wip` (29fc341b): holds #3272 be7d2092, 16 test failures from the joins fixed, all of tests/gridspine running again. It then takes #3272's joined head. Open: backend files, eight templates against #3272, pre-push, PR text, five reviews. |
| #3238 | claude/fault-motors | 50e37bd3 on the PR | Merge of master 20b89ef8 and one fix from it on `claude/fault-motors-wip` (47a9c2cc); engine tests 2,999 pass. Open: backend files, pre-push, push to the PR, PR text, renewals. |
| #3392 | claude/rating-names-assumed-fault-level | 94c65c29b85e6df9a7aa0d9841a53abd33c8c432 | Not started. GK NOT OK of 24 December has one ask (a rating that did not settle must win over every other one, with its own sentence; tests for busbars and switches). Label missing. |

## Done

- #3224: master merged (076946ba7), the two tests the reviewers asked for, the joint search prices the bays of a peak current outside its hours and says why a cost is not confirmed, #3383 joined (f75241093), and a transformer or cable that stands in no period of the study gets no bay (d82df8895, GK's choice). Cost table measured again on eight templates; the owner said yes to the new figures (+271,800 EUR for both data centres). Finance's NPV table is in the PR text.
- #3256: merged twice with #3224; all four OKs were on 4c89794a except Security.
- #3272: merged with #3256; Security's ask of 29 December is in (`_not_costed` reads only a whole number from 0 on); eight tests of master follow the rows that are not costed.
- #3336: nine conflicts with #3272 solved by hand (commit message lists them).

## Next steps

1. #3256: check the job's result, PR text line 1 (head d82df889), ask GK, second pass, Security, UX.
2. #3272: read the test log, pre-push check, PR text, ask GK, second pass, UX, Security, finance.
3. #3336: merge #3272's head. `BayRule(..., campus_spec["campus"])` in `select_assets` must become `before=...`, because #3224 added the field `absent` before it. Then all of `tests/gridspine`, the backend files, the eight templates against #3272 (the PR says no cost moves), pre-push, PR text, all five reviews (it never had a second pass or Security).
4. #3224: when the five renewals are in, `scripts/coord/premerge.sh 3224` and "ready for batch" to the merge lead; it gets a batch of its own.
5. #3238, #3392.
6. When the measuring script binds the hybrid template's prices (another session's PR), measure the ninth template once.

Waiting for: the five verdicts on #3224 @d82df889.

## Findings not on GitHub

- A targeted test run is not enough on this stack: #3272 needed all of `tests/gridspine` to find five tests of master that looked at the last row of the purchase table or expected no row. With the label, CI skips a PR's own tests.
- Backend tests started inside a git worktree import `gridspine` from the main checkout unless `PYTHONPATH=<worktree root>` is set.
- `tests/template_figures.py solve` fails for the hybrid plant because the script does not bind the commercial prices as create-from-template does. The app is not affected (`tests/test_eh_ipp.py` passes on master).
- The cost table of #3224 approved on 25 December was not overtaken by a merge: the old head a11cf12b buys the same 31.5 kA board from a fresh solve.
- #3606 (cable without a loading figure) changes `_compliance`'s cable row and the end of `select_assets`; whoever lands second joins.

## Measurements and local test results

- #3224 @d82df889: `python -m pytest tests/gridspine/test_campus*.py tests/gridspine/test_switches*.py -n 2 -p no:randomly`: 2,774 pass. Eight backend files around the years of service, bays and schedule: pass. `tsc` clean, 278 page tests pass. Pre-push check passes (mapped backend tests cut off at their time limit without a failure).
- #3224 figures (same solved networks, master cf449f89 → branch): data centre 5,943,900 → 6,215,700 EUR; staged 6,309,600 → 6,581,400 EUR; other six templates: investment unchanged. Unchanged by the #3383 join.
- #3272 @24be10dc: `python -m pytest tests/gridspine -n 3 -p no:randomly`: 11,740 pass after the fixes; only the two `test_packaging.py` tests fail (gridspine is not installed as a package here). 17 backend files and 12 page test files (438) pass.
- #3336 @0b48a71a: 397 of 399 selected engine tests passed before #3272's test fixes came in; not run since.

## Files only I should change at the moment

The six branches above. Nothing outside them.
