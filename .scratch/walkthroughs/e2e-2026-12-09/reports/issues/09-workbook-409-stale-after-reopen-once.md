# Results workbook returned 409 `results_workbook_stale` after solve → investment case → reopen with no edits (once)

Status: needs-triage
Severity: major
Area: reports (e2e walkthrough 2026-12-09)

## What I saw

Sequence on a fresh H2 hub project: set site anchor, open, solve, run the investment case, then open the project in a new session and GET /api/results/workbook.xlsx: 409 "The inputs changed since the solve". After one more solve it worked, and the same sequence on the data-centre template and again on the H2 hub (reopen without IC rerun) returned 200. Not reproduced, so the cause is unknown; suspect the input fingerprint differs between a network loaded from disk and the one solved right after creation. The 409 text offers "export the stored run instead" but the picker shows no such control.

Why it matters: a user with a solved, untouched project is refused the export.

Suggested fix: reproduce with fingerprints logged at solve and at export; give the 409 a button for the stored run.
