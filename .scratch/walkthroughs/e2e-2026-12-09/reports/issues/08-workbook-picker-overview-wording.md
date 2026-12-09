# Workbook picker says Overview "Needs a run with several investment periods"; About says "not exported to Excel yet"; the file always has an Overview sheet

Status: needs-triage
Severity: polish
Area: reports (e2e walkthrough 2026-12-09)

## What I saw

In the Results workbook picker the Overview line under Capacity expansion is greyed with "Needs a run with several investment periods", and the workbook's About table lists `Overview | not exported to Excel yet`, while the file's second sheet is an Overview with KPIs. Three statements for one thing.

Why it matters: a user cannot tell whether the Overview is included.

Suggested fix: name the periods-comparison view and the KPI sheet differently.
