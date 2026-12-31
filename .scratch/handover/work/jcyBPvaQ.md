# Money year of the investment case (builder)

Session: session_01G7qCuj7yNRsgpdjcyBPvaQ. State of 31 December 2026, 08:05Z.

## Tasks and PRs

- Open: **#3628**, branch `claude/finance-follow-ups`, head f29bd74846aee090ca80a1862c475878387d6ec3, base master
  (01dbd662 is merged in).
- Merged: #3143 #3166 #3192 #3193 #3168 #3194 #3195 (contract chain) and #3427 (MONEY-YEAR-2 and -3).

## Done

#3628 holds: refusal of an escalation of -100 % a year or less; rates written out; an ageing battery beside a
two-way grid supply; variable costs of another year named; a plant without an owner at its cost in the case's
money; a report without a currency. The PR description says each in full.

## Unpublished

Nothing. Both branches are pushed and clean. Only helper scripts are in the container; nothing depends on them.

## Next step, and what I wait for

1. Reviews of #3628, asked on 31 December: finance (message stored, that session had not started), app, UX.
   No verdict yet.
2. Then the engine second pass (session_01G7qCuo2Nt1LAKgWndJ6jns), which comes after the gatekeeper.
3. Then `scripts/coord/premerge.sh 3628`, `ready for batch <sha>` to the merge lead, one line to the coordinator.

Open question to finance: should a business case with its own typed lines refuse such an escalation too, in this PR?

## Findings not on GitHub

None open. The notes of UX and finance on #3427 (a rate shown as "1e+08 %"; an escalation of -100 % or less) are
fixed in #3628.

## Measurements and local results

Command: `cd pypsa-gui/backend; PYTHONPATH=$PWD:<repo> python -m pytest -q -p no:cacheprovider <file>`.

- Hybrid `eh_ipp_hybrid`, the same on master 01dbd662 and on the branch: purchase 113,832,524.76, project NPV
  23,419,193.40, IRR 8.865 %, equity NPV -1,433,841.55 EUR. Solved with the helpers of `tests/test_eh_ipp.py`:
  `_solve(T.solver_config(TID))`, then `_case(n, cfg)`.
- 189 of 190 affected backend files, 34 QA drivers, both audits and the pre-push script pass. Vitest: 14,827 of
  14,828; the one failure was a report without a currency in `chapters.test.ts`, corrected, and that file passes.
- `test_harness_run_eh_site_v4.py`: 125 passed and none failed when cut off at 25 minutes; running again to the end.
- Not run: `test_campus_electrical_service.py` (slow).

## Files only I should change at the moment

Under `pypsa-gui/backend/`: `services/results/case_money.py`, `services/finance/money_text.py`,
`services/results/battery_fade.py`, `tests/test_case_money_*.py`, `tests/test_money_text.py`.
