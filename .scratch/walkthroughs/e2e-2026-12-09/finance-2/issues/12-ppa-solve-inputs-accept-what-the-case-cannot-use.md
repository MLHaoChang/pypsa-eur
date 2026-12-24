# PPA solve inputs: a target IRR up to 1000 % and a blank contract with two PPAs are saved without an error

Status: ready-for-agent (rechecked 2026-12-22 on f11b1555: still there, by reading)
Severity: minor
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

`models/finance.py` `SolvePpa.target_irr` is `Field(gt=-1, lt=10)`: 8 (800 %) is valid. A blank `contract_id` is saved although the case has two owner-sold PPAs; the engine then answers `solve_ppa_ambiguous_contract` only after a run. The form's hint reads '(blank: the case's single owner-sold PPA)'.

## Why it matters

Both mistakes are visible at the field and are found two runs later.

## Suggested fix

Bound the target to a share a project can aim for (for example `lt=1`), and refuse a blank contract at save when more than one PPA exists (422 at `solve_ppa.contract_id`, which the form already shows). Backend finance code: GK B.

Shots: shots/08-ppa-target-irr-150-percent.small.png
