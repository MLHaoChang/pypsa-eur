# Shared walk 08: Rename and scenario-create accept names later steps refuse

Status: needs-triage
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

Rename to `Grid (v2)` answers 200; Save a Copy then answers 400 "Invalid project name", naming the source. `x/y` is accepted and cannot be opened or deleted by name. A scenario forked from a renamed project also exports under its base's old name.

## Where

Apply `_PROJECT_NAME_RE` at both entry points and stop refusing existing names in `_save_source_dir`; write the row's name in `_copy_scenario_db`.

## Evidence

Reproduced in-process by the code review.
