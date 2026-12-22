# Parse the shipped YAML files once

Status: needs-triage
Type: task

`gridspine/templates/campus_assets.py:206` and `grid_codes.py:726` parse files that ship with the app on each call, using PyYAML's slow pure-Python loader.

## Measured on the staged microgrid, with the faster loader

- Result reads 8.0 → 5.7 s.
- Results workbook 3.9 → 2.9 s.
- Results identical.

## What to do

Use `yaml.CSafeLoader`, falling back to `SafeLoader` where the C library is missing, or keep the parsed default file. If it is kept, hand out copies, because callers may change what they get.

## Done when

- Both loaders give equal data for every shipped file.
- A file the user supplies is read again when it changes.

Size: S. Risk: low. Trial patch: `yaml`. Engine code: GK A.

Source: `.scratch/performance-2026-12-22/README.md`.
