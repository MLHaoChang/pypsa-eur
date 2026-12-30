# Guided step 3 shows the grid-strength message twice, in a banner and in the Site list

Status: needs-triage; partly done (#2565), checked 2026-12-30; left: The unsized case is fixed, but for other causes the same grid-strength message still appears twice.
Severity: polish
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

Step 3 'Connection & grid': the amber banner and the 'Grid strength' row carry the same 45-word sentence ('Grid strength not confirmed: the lowest short-circuit ratio is 5.68 at Grid, but the inverter capacity behind it is incomplete ... a solve sizes it'). The row also repeats 'data missing' in front of it. Also: after the reliability study, 'BESS new' stays 'none built', so 'a solve sizes it' may not clear it.

## Why it matters

The same long text twice pushes the Site card below the fold, and the fix it names may not change anything.

## Suggested fix

Show the full sentence once; let the row say 'not confirmed, see above'. Check that a solve really sizes the batteries (the study chose 0 MW).
