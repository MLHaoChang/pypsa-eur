# Solved PPA price reads 'not established' when no PPA price was asked for

Status: fixed in PR (this walk)
Severity: minor
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

Data-centre and microgrid investment cases: 'Solved PPA price for the target IRR: not established', with no reason. Neither case ticks 'Solve for a PPA price'; the engine runs the solve only when the finance inputs ask (`engine.py` `fin.solve_ppa is not None`), so there is nothing to establish.

## Why it matters

Same wording problem as finance 05 (DSCR with no debt): 'not established' means a number is missing and could be fixed.

## Suggested fix

Read 'n/a: no PPA price was asked for (Finance inputs > Solve for a PPA price)' when the report carries `solve_ppa_status: null`. Done in the fix PR with a test.

Shots: shots/02-dc-investment-case-light.small.png
