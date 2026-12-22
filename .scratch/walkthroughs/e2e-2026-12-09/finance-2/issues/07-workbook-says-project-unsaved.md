# Results workbook: About says 'Project: (unsaved)' and the file is called investment_case_investment_case.xlsx

Status: done (#2415; rechecked 2026-12-22 on f11b1555: seen in the workbook)
Severity: minor
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

Header 'Export (xlsx)' on the data-centre case (project saved, autosave on): About sheet row 'Project' reads '(unsaved)'. `build_workbook(report, project=None)` takes the project name, but the route (`routers/results.py` `get_investment_case_export`) never passes it. The download name repeats the case id ('investment_case_' + 'investment_case').

## Why it matters

The workbook is the file that leaves the tool; it names no project.

## Suggested fix

Pass the loaded project name from the route and name the file after it. Held: `routers/results.py` belongs to the Reports walk (#2436/#2443); start after they merge.

Shots: shots/02-dc-investment-case-light.small.png
