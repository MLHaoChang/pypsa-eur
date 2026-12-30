# A financial PPA whose first-year difference is exactly 0 is dropped in every year

Status: done (#3143); merged 2026-12-28, checked against master 2026-12-30
Severity: major
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

`services/finance/cashflow.py:210` and `engine.py` `solve_ppa` skip a line with amount 0 although its two legs escalate differently. Price 60 against a flat 60, indexation 2 %, export 0 %: NPV 26,319; right about 98,795 (59.999 gives 98,787). Needs an exact 0: flat or typed reference prices.

## Suggested fix

Skip only when the line carries no `price_qty_mwh` either. Repro: `../repro/rev-a/r2_zero_difference_line.py.txt`.
