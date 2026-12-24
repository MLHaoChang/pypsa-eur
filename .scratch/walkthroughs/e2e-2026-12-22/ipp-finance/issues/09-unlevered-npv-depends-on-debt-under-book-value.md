# With the book-value terminal method the unlevered project NPV depends on the debt

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

The levered book value (with interest during construction) is also used in the unlevered cash: -107,902 without debt, -98,008 with it. Also: the debt sources table ignores grants (equity 324,912 shown, 124,912 paid).

## Suggested fix

Repro: `../repro/rev-a/r4_debt_leaks.py.txt`.
