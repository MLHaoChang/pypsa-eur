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
