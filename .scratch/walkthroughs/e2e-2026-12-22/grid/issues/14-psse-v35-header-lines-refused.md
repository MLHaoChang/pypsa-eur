# PSS/E v35/v36 files with @! header lines are refused

Status: needs-triage
Severity: major
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/imports/at.py`; not re-run by the walking session

## What is wrong

`ingest/psse_raw_parse.py:322,434` never skips `@!` lines; our raw_writer docstring says PSS/E writes them itself. Error: 'REV is not a number'. Probably blocks most real v35/v36 files. Also (`psse_misc.py`): a transformer line that starts with a bare 0 is taken as the end of the section.

## Fix

Skip `@!` lines keeping line numbers, about 5 lines; test end-of-section on a record's first line only, about 10.
