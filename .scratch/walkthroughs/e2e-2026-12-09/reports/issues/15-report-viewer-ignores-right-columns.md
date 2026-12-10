# Report viewer ignores right_columns

Status: done (#2512)
Severity: minor
Area: reports (follow-up of #2499)
Source: UX 2 (1) follow-up on #2499

## What

The in-app report viewer renders tables without honouring right_columns, so numeric columns are left-aligned while the exported documents right-align them.

## Comments

- 2026-12-10: Declare `right_columns` on the other figure tables too, e.g. the assumptions Value column (UX 2).
