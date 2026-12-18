# Import preview lists the same 60-word thermal-rating sentence once per line

Status: needs-triage
Severity: polish
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

case14.raw preview: ASSUMED (26), the first five rows are 17 lines each with 'the file gives no thermal rating (a normal rating of 0 means unrated), so a bound that never binds is used: 10 x the total load ...'. 'Show all' opens 21 more.

## Why it matters

The one fact (no ratings in the file, a never-binding bound used) is buried in 17 copies. A user cannot see the other assumptions.

## Suggested fix

Group assumptions by kind: one row 'Thermal rating, 17 lines: not in the file ... (list)'.
