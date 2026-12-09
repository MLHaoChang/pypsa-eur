# E2E walkthrough: Grid studies and compliance - 2026-12-09

Owner decisions: WALK-E2E-1, WALK-FIX-1. Real app (API :8000, Vite :5173, system Python), dev admin, 1440x900, Playwright. Intended use read from `.scratch/grid-compliance`, `.scratch/datacenter-grid-readiness`, `.scratch/psse-import`, `.scratch/dgs-import` and `pypsa-gui/CONTEXT.md`.

## What was walked

1. Created `eh_datacenter` from the template; Guided step 1: the location blocker ('Open here') opened the site-location drawer; entered 52.52 / 13.40 (Berlin) and confirmed. The coordinates persisted.
2. Guided step 3 (Connection & grid): Site card, grid strength, connection limit, readiness count (7 to look at, 19 not yet known).
3. Reliability study ('Run study', about 5 min), then Guided step 10: verdict, Grid plan card, 'Run grid checks' (draft, solve prompt, solve, then '6 of 6 checks pass, 2 without a limit' in about 25 s on the second try).
4. Expert: Grid study (Island, Backup, Intent comparison, TRGC), Grid study results > Grid code & connection (PCC compliance table, harmonic scan, dips and restarts, PSS/E cases, PowerFactory cases); downloaded one PSS/E and one DGS zip; light and dark.
5. TRGC tracker: opened deliverable 01 (status buttons, data list, freeze, pack, TSO comment log).
6. Import: New project > Import file > `case14.raw` (PSS/E): preview, assumptions, Create project.

Works as intended: the grid checks gate on a solved project with a plain message; every assumed limit carries an ASSUMED tag; unknowns read NO LIMIT / NOT RATED; PSS/E and DGS zips download with a manifest; the RAW preview names what it holds and what it assumed; dark theme reads cleanly.

Not walked (budget): the off-grid island and US-coordinate cases (already filed: microgrid 07, DC-07), EMT upload and judge, contingency list and background harmonics upload, grid-code PDF extract, DGS import, island cuts and GFM settings, chat tools, TRGC freeze and pack build, the grid study of an imported network. Control-strategy and grid-strength engine notes for DC 12a: none new.

## Findings

| id | what is wrong | severity | action |
|---|---|---|---|
| 01 | PSS/E and PowerFactory case lists are sorted as text: hour 0, 109, 111, 12, 13, 135, 159, 167, 83 | minor | fix small |
| 02 | The PSS/E and the PowerFactory download for the same hour save as the same file name | polish | fix small |
| 03 | Guided step 10 Grid plan still says the solve has not run after the solve finished | minor | file (needs-triage) |
| 04 | The TRGC (SAGC) compliance chain shows on a Berlin site whose scorecard applies EU RfG/DCC | major | file (needs-triage) |
| 05 | Dips and restarts card shows 0 t/yr and a DEMO banner on a project with no process units | polish | file (needs-triage) |
| 06 | Cable loading reads PASS with a worst value of "-- %" and the detail "no cable" | minor | file (needs-triage) |
| 07 | Guided step 3 shows the grid-strength message twice, in a banner and in the Site list | polish | file (needs-triage) |
| 08 | Importing a PSS/E .raw proposes the case title comment as the project name | polish | file (needs-triage) |
| 09 | Import preview lists the same 60-word thermal-rating sentence once per line | polish | file (needs-triage) |
| 10 | An imported PSS/E case opens in Guided Hub design with the hub tour | minor | file (needs-triage) |
| 11 | Opening Grid study logs a 404 (intent-comparison); Grid study results logs a 409 (gridspine status) | polish | file (needs-triage) |
| 12 | Status bar shows "LP objective: EUR 44 m" while the Grid plan says the solve has not run | polish | file (needs-triage) |
| 13 | A browser that resumes the stored project after the server forgot it gets "Refusing to overwrite project ... with an empty network" | minor | file (needs-triage) |

Counts: 1 major, 5 minor, 7 polish, 0 blocker. For other areas: 10 (Project setup).

## Shots

`shots/*.small.png`: s2-gridstudy (Expert Grid study), s12-step3-light (Guided step 3), s14-after (Grid plan after the solve), s17-gsr and s19-psse (results tab, PSS/E cases), s19-psse-dark, s21-trgc, s22-d01, s23-b (RAW import preview).
