# A refused case gives a report chapter of nine "not established" rows and no reason

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

`services/reports/evidence.py:1003`, `chapters.py:107-198`. The payload and table were reproduced; the final .docx was not opened.

## Suggested fix

Carry the refusal into the chapter as one disclosure line.
