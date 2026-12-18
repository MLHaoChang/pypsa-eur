# Guided step 10 Grid plan still says the solve has not run after the solve finished

Status: needs-triage
Severity: minor
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

Step 10 > Grid plan > Run grid checks on an unsolved project shows 'Run the solve'. I ran it. The same page then read 'Hour-by-hour operation: Solved' next to 'The grid checks come from the hour-by-hour solve of the whole network, which has not run yet. Run it, then try again'. Reopening the step cleared it (Run grid checks then ran in about 25 s: '6 of 6 checks pass, 2 without a limit'). Seen once; the cause is not found.

## Why it matters

Two cards of one section contradict each other, and the user is told to run a solve they just ran.

## Suggested fix

Check that the Grid plan card refetches when the solve job ends (RunGridChecks.tsx; hubDesign files are near held PRs, so file).
