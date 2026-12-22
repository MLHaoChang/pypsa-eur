# Cable, switchgear and compensation ratings are chosen from the solved cases only

Status: needs-triage
Severity: major
Review: GK A, high priority (GK A (59) 6: an unknown is never counted as passing)
Area: grid (found while fixing issue 06, PR #3061)

## What is wrong

Issue 06 made the compliance verdict say when an hour or an N-1 case has no load-flow solution. Five places still choose a rating from the cases that are left, without saying so:

- `gridspine/drivers/campus_study.py::rate_campus` chooses cables from `campus_lf_line.csv`, which has no row for an unsolved case. The unsolved case is usually the one with the highest current.
- `gridspine/static/campus_reactive.py::size_compensation` skips an hour whose correction has no solution. The compliance row now says how many hours that is; the sizing table and what reads it do not.
- The campus panel's transformer table shows the recommended size without the `unconverged_hours` that the API already returns (`CampusElectricalPanel.tsx`, needs UX). The equipment schedule and the compliance row do say it.
- `gridspine/drivers/campus_study.py::_vs_period` takes the planned load of the voltage-stability screen from the solved hours only, without naming the others.
- The assistant's `campus_get_study` tool (`harness/catalogue_tools/campus_electrical.py`) describes the transformer sizes without mentioning `unconverged_hours`.

## Fix

Mark each rating as not confirmed when a case it should have read is unsolved, naming the case, as `campus_compliance.withdraw_unsolved` does.
