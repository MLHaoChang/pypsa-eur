# PDF: the Template assumptions table wraps its last column every ~15 characters

Status: ready-for-agent
Severity: minor
Area: reports (e2e walkthrough 2026-12-09)

## What I saw

In the 21-page PDF, Table 10 (Template assumptions) puts the long source text in a very narrow column ("Windkraftanlag / en 16, 3.1.6 / Photovoltaikanl / agen 20"), so one row runs over most of a page and splits words. Not fixed: needs a column-width rule in the docx writer and a look at the rendered page; I did not have the budget to verify a fix visually.

Why it matters: the appendix is where a client checks sources, and it is hard to read.

Suggested fix: give the table a wider last column (or landscape section) in `services/reports/docx_writer.py`.
