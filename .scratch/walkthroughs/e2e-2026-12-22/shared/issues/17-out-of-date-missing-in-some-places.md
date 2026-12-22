# Shared walk 17: Out-of-date results are not marked everywhere

Status: needs-triage
Severity: major
Area: shared layer (e2e-2026-12-22)

## What happens

After an edit the results tabs say "Out of date". The status bar ("LP objective: € 3.5 m"), the results header ("solved · 1.85 s"), the Guided app header ("Idle"), Compare and the assistant's `get_simulation_status` (`dispatch: "fresh"`) do not.

## Where

One freshness source for all of them. Compare also belongs to 02.

## Evidence

Browser, both modes; tool results read.
