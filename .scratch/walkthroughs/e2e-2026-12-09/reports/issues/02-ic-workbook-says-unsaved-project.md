# Investment-case workbook: About says Project "(unsaved)" and the file is named investment_case_investment_case.xlsx

Status: done (#2443; verified on master: the IC export route names the file and About after the open project, test_investment_case_routes)
Severity: minor
Area: reports (e2e walkthrough 2026-12-09)

## What I saw

Exporting the stored investment case of the saved project wk-h2 gives About > Project `(unsaved)` and the download name `investment_case_investment_case.xlsx`. The results workbook of the same project names the project correctly. Fix: the export route passes the open project to the builder and names the file after it. Fixed in the fix PR with a route test.

Why it matters: a file sent to a bank or colleague carries the wrong project line and a name that repeats itself.
