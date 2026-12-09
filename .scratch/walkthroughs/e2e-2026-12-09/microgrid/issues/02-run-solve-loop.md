# Guided: investment case needs a solve, and running the solve marks the study out of date; the link then lands on a step with no Run button

Status: ready-for-agent (owner MG-02 (a): retarget the stale-results button to section 9; after #2409 merges)
Severity: major
Area: microgrid (e2e walkthrough 2026-12-09)

## What I saw

Step 10 (Guided). After Run study, 'Run the investment case' shows 'needs: A solved project - Run the solve'. Clicking 'Run the solve' solves in place, but Results then show 'Out of date ... the network was solved since' with a 'Go to Goal and run the study' button. That button opens section 8 (Goal), which has no Run button; Run lives in section 9. After running the NPV appeared (EUR 1.7 m, matches the DC45 pin) but the page still said 'Not all figures describe the current design: Expected shortfall is out of date.'

## Why it matters

One Run study should leave the user able to read both verdict and NPV. As it is the user runs the study, the solve, then the study again, and the stale banner outlives the work.

## Suggested fix

Fix small candidates: (a) point the stale button at 'Readiness and run' (section 9); (b) when the prerequisite is the solve, run the study's solve as part of Run study, or do not mark the study stale for a solve that carries the same inputs. (b) is engine/flow work: triage. Files are in `hubDesign/cards/ResultsCard*` next to PG 14 / GR 11 work.
