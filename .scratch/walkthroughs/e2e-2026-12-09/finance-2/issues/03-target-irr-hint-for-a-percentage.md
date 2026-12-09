# Target equity IRR accepts 8 (800 %) and 1.5 without a word

Status: fixed in PR (this walk)
Severity: minor
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

Expert, Economics, Solve for a PPA price: the field is labelled '(share)'. Typing 1.5 and then 8 (what a user who thinks in percent types) saves; with 8 the headline prints 'Solved PPA price for the target IRR: 52,780.09 per MWh' as a result, with only the sign-change caveat beside it.

## Why it matters

A unit slip gives a plausible-looking headline that is off by three orders of magnitude.

## Suggested fix

The field hint now says what a value of 1 or more means ('a share: 8 is 800 %; enter 0.08 for 8 %'). Done in the fix PR. The server accepts up to 1000 % (`SolvePpa.target_irr` is `gt=-1, lt=10`): see 12.

Shots: shots/08-ppa-target-irr-150-percent.small.png
