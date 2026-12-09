# Solved PPA price reads 'not established (solve_ppa_ambiguous_contract)'

Status: fixed in PR (this walk)
Severity: minor
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

Expert, Economics, Finance inputs: 'Solve for a PPA price' with the contract left blank, on the IPP (two owner-sold PPAs, `ppa_pv` and `ppa_wind`). The form saves without complaint. After 'Run the investment case' the headline row reads 'Solved PPA price for the target IRR: not established (solve_ppa_ambiguous_contract)'. The same row prints the other engine codes (`solve_ppa_contract_not_found`, `solve_ppa_not_linear`, `solve_ppa_no_root:...`) the same way.

## Why it matters

The user is told to read an engine code. The one fix (name the contract) is not said anywhere.

## Suggested fix

Words for each status in `financeModel.ts`, the code kept in the row's title (the pattern the LCOS reasons use). Done in the fix PR with a test.

Shots: shots/07-ppa-solve-form.small.png
