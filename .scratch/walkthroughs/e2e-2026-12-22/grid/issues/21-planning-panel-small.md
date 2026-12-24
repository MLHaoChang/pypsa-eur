# Planning panel: stale ledger, Resume re-solves, packet names the next source

Status: needs-triage
Severity: polish
Review: UX 2
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/planning/r9_resume.py`; not re-run by the walking session; the ledger and packet points are code traces

## What is wrong

(a) GridspinePanel.tsx:111-116: the assumptions ledger is not refreshed after a run. (b) 'Resume' solves the unit commitment again. (c) SpecialistPacketTab names the editable config's source, not the run's. (d) PUT config with from_dispatch is refused after an upload. The panel's missing stale notice is already listed in `.scratch/project-io/issues/07`.

## Fix

1 to 10 lines each.
