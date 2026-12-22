# PowerFactory export writes gensets as static generators

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app); the walk's DGS file also has gensets as ElmGenstat

## What happened

Gensets are `ElmGenstat` with no subtransient reactance, and `not_written` is empty. A PowerFactory short circuit cannot match the fault levels shown.

## Cause and suggested fix

`gridspine/handoff/dgs_writer.py:598`. PSS/E and PowerFactory writers: check open PRs #3038 and #3039 (same folder) first. About 40 lines, or 5 to list it as not written. Repro: repro/rev-b/r1_exports.py
