# The report chapter's Minimum DSCR should say 'n/a: there is no debt' for an all-equity case

Status: ready-for-agent (rechecked 2026-12-22 on f11b1555: still there, by reading)
Severity: minor
Area: finance (e2e walkthrough 2026-12-09; asked for by UX 2 on #2459)

## What I saw

#2459 words the investment-case tab's DSCR, LLCR and PLCR as 'n/a: there is no debt' when the case has no debt tranche. The report chapter (backend `services/reports/chapters.py`, Minimum DSCR) is a separate renderer and still has its own wording for the same case.

## Why it matters

One project, three screens (investment tab, business case, report) should word the same missing ratio the same way.

## Suggested fix

In `chapters.py`, print 'n/a: there is no debt' when the debt section lists no tranche, as the tab does. Backend, GK B2 gate; the Reports walk owns `docx_writer.py` (#2443), so check for overlap first.
