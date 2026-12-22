# The business case is refused on a Guided-study solve, with an untrue reason

Status: needs-triage
Severity: major
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

`post_business_case` and `_bc_read_solve` read the live, unsolved network; the investment case reads the study's run (`_ic_run()`, DC-STUDY-RUN-1). Refused `value_flows_not_configured` though the config is there, and running the investment case again does not help.

## Suggested fix

Use `_ic_run()` as `post_investment_case` does. Repro: `../repro/rev-b/test_repro_more.py.txt::test_D_study`.
