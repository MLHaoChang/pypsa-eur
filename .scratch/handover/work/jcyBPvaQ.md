# Money year of the investment case (builder)

Session: session_01G7qCuj7yNRsgpdjcyBPvaQ. State of 31 December 2026, after the push of 85417b32.

## Tasks and PRs

- Open: **#3628**, branch `claude/finance-follow-ups`, head 85417b32717dbf5ac2965e54b14199a59cb8822e, base master
  (01dbd662 is merged in).
- Merged: #3143 #3166 #3192 #3193 #3168 #3194 #3195 (contract chain) and #3427 (MONEY-YEAR-2 and -3).

## Done

#3628 holds: refusal of an escalation of -100 % a year or less; rates written out; an ageing battery beside a
two-way grid supply; variable costs of another year named; a plant without an owner at its cost in the case's
money; a report without a currency. The PR description says each in full.

## Unpublished

Nothing. Both branches are pushed and clean. Only helper scripts are in the container; nothing depends on them.

## Next step, and what I wait for

1. Finance, app and UX approved f29bd748 (on the PR); renewals asked on 85417b32 (one small commit: stored cases with
   an escalation of -100 % or less read out of date; a wording).
2. Second pass asked on 85417b32 (session_01G7qCuo2Nt1LAKgWndJ6jns).
3. Then `scripts/coord/premerge.sh 3628`, `ready for batch <sha>` to the merge lead, one line to the coordinator.

## Findings not on GitHub

None open. The notes of UX and finance on #3427 (a rate shown as "1e+08 %"; an escalation of -100 % or less) are
fixed in #3628.

## Measurements and local results

Command: `cd pypsa-gui/backend; PYTHONPATH=$PWD:<repo> python -m pytest -q -p no:cacheprovider <file>`.

- Hybrid `eh_ipp_hybrid`, the same on master 01dbd662 and on the branch: purchase 113,832,524.76, project NPV
  23,419,193.40, IRR 8.865 %, equity NPV -1,433,841.55 EUR. Solved with the helpers of `tests/test_eh_ipp.py`:
  `_solve(T.solver_config(TID))`, then `_case(n, cfg)`.
- All 190 affected backend files, 34 QA drivers, both audits and the pre-push script pass. Vitest: 14,827 of
  14,828; the one failure was a report without a currency in `chapters.test.ts`, corrected, and that file passes.
- `test_template_finance_defaults.py`: two `eh_h2_hub` pins fail with HiGHS 1.14.0 (this container), on master too; they
  are for 1.16.1.
- Not run: `test_campus_electrical_service.py` (slow).

## Files only I should change at the moment

Under `pypsa-gui/backend/`: `services/results/case_money.py`, `services/finance/money_text.py`,
`services/results/battery_fade.py`, `tests/test_case_money_*.py`, `tests/test_money_text.py`.
