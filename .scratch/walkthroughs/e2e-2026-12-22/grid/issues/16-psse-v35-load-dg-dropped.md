# PSS/E v35+ distributed generation on a load is dropped silently

Status: needs-triage
Severity: minor
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/imports/psse_misc.py`; not re-run by the walking session

## What is wrong

`psse_raw_parse.py:767` parses DGENP/DGENQ/DGENM and does not use them: PL 50, DGENP 30 imports as 50. That the net load is meant is from general knowledge, not checked against the manual.

## Fix

Net it or add a generator, and report it.
