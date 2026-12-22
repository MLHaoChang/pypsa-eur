# The Excel input workbook imports assets on a missing node or with an unknown type without a word

Status: needs-triage
Severity: minor
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/imports/xl3.py`; not re-run by the walking session

## What is wrong

`ingest/excel_import.py:516,983`. A load on bus 'Bb' instead of 'B': empty report, then Run fails with a consistency error. Same for a line with a custom type.

## Fix

Report them, about 20 lines.
