30 December: PR opened from `claude/end-value-real-rate`; the text and the table for all nine examples are in `end-value-pr.md`. What follows is older.

# END-VALUE-1: where it stands, 24 December

Branch `claude/wip-end-value-real-rate` (local name `claude/end-value-real-rate`), on #3213's head 2c4bef9275. No PR yet; it opens when #3213 is on master.

- Nine examples measured after the merge: `table/end_value.md`. Only ammonia moved.
- Finance backend tests after the merge, in three parts: 4,335 and 4,342 passed, 30 skipped, none failed. The other part was at 94 % with no failure when the machine was lent out: run it again.
- Frontend: 1,782 tests of the hub design and the investment case pass, type check clean.

Still to do: the last part of the finance tests, all frontend tests, prepush, the PR (reviews: GK finance, GK A, second pass, UX). Both hydrogen hubs again after HUB-FC-1.

## 25 December, 02:15Z: paused by the coordinator (usage limit, go on only when told)

- Merged with master f3af7ee1. Finance backend tests: 3,962 passed, 1 skipped. All frontend tests: 14,001 passed.
- The pre-push check was stopped part way. Its one failure so far: `ruff format` on `services/finance/business_case.py`, `tests/test_battery_wear.py`, `tests/test_business_case_engine.py`.
- Next: format those three, mutants on the changed finance lines (`scripts/coord/mutants.py`), pre-push check, then the PR with `end-value-pr.md` as its text. Reviews: GK finance, GK A, second pass, UX.

## 29 December: rests until 4 January, 17:00Z, with #3416 (owner's priorities, told by the coordinator)

- Merged with master 21fe9b3ec. Master now pays the first investment in the prices of the year it is paid (E5-24); the end value still starts from the cost in the case's money and moves it once, to the last study year. The pins hold both changes and were checked by hand.
- Nine examples measured again: table in `end-value-pr.md`. 7 % WACC, as shipped.
- Finance backend tests: 4,040 passed, 1 skipped (master 8f0f1df47). All frontend tests: 14,434 passed (master 21fe9b3ec). Mutants done.
- The pre-push check was stopped part way with no failure so far.
- Next: merge master, finance tests and pre-push check again, push to a PR branch, open the PR with `end-value-pr.md` as its text. Reviews: GK finance, GK A, second pass, UX. Both hydrogen hubs again after HUB-FC-1.
- Measuring the nine: copy `table/measure_nine_cash.py` to `pypsa-gui/backend/tests/test_zz_cash.py` in a worktree (do not commit it there), set `TID=<template>` and `OUT=<file.json>`, run `pytest tests/test_zz_cash.py::test_cash`. Compare the files of two worktrees.
