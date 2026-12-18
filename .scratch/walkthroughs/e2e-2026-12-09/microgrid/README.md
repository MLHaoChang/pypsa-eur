# E2E walkthrough: Microgrid (`eh_microgrid`) - 2026-12-09

Owner decisions: WALK-E2E-1, WALK-FIX-1. Real app (API :8000, Vite :5173), dev admin, 1440x900, Playwright.

## What was walked

1. Created `eh_microgrid` and `eh_microgrid_staged` from the template (API). Opened `eh_microgrid` in Guided light and dark, and Expert light.
2. Guided steps 1-10: Project & site (blocked by missing location, fixed in the UI), Assets & sizing, Readiness and run, Run study (reliability study finished in under a minute), Results (verdict, shortfall, design cost, sized design, risks), Improve, Run the investment case (needs a solve; solved; NPV EUR 1.7 m).
3. Expert: Grid study (Island card, unit control modes, Grid connection page, Study settings run), Results tabs.

Not walked (budget): the staged template, the GFM recommender/tuning, adequacy tools beyond the Guided result, campus electrical net results, dark theme in Expert. Control-strategy notes for DC 12: the Island card lists BESS and island battery as grid-forming (droop) and PV/wind as grid-following (Q/U), each with 'Edit in asset', and exposes the raw island JSON; nothing new to file beyond 07.

## Findings

| id | severity | what is wrong | action |
|---|---|---|---|
| 01 | major | Island Microgrid example fails its own reliability goal out of the box, and the top recommendation is circular | file (needs-triage) |
| 02 | major | Guided: investment case needs a solve, and running the solve marks the study out of date; the link then lands on a step with no Run button | file (needs-triage) |
| 03 | minor | 'Open here' on the 'site has no location' blocker opens a drawer titled 'Snapshot range & weightings' | fix small |
| 04 | minor | Every ready-made example starts 'Not ready to run' because it has no site location | file (needs-triage) |
| 05 | polish | Reliability bar: '0' and 'Goal' labels collide at the left edge | file (needs-triage) |
| 06 | minor | Autosave is on (5 min) in Guided and off in Expert for the same project | file (needs-triage) |
| 07 | major | Grid study on an off-grid island shows data-centre UPS intents and a 25-item TSO compliance chain | file (needs-triage) |
| 08 | polish | Expert header says 'Run study (1 out of date)' without saying which study | file (needs-triage) |

Other areas: none found. Shots: `shots/*.small.png` (guided start, assets, run, results, improve, expert grid study).
