# Parse the shipped YAML files once

Status: done (#3091)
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

## Comments

**22 December 2026, GK A2 (3): plan GO with conditions** (performance 04 + 05 + 06 in one PR, one commit each; checked against master 3ec1ec89 and linopy 0.8.0).

> 06, YAML
>
> C1. `load_asset_library(path)` also reads library files that are not the shipped one (campus_electrical_service.py, equipment_schedule.py), and the other readers take a `path` too. Use the fast loader only when the file is the shipped one, or show that a malformed user file gives the same refusal type and text as today.
>
> C2. Each call still returns a fresh object, so a caller that edits its copy changes nothing for the next one. One test.
>
> C3. Test the fallback with CSafeLoader missing.
>
> C4. Please do not call the module `_yaml`: PyYAML ships a top-level module of that name. `yaml_read.py` or similar is fine. Run `tests/test_packaging_requirements.py`.
>
> WHOLE PR
>
> D1. Before review, put in the body: the hashes you listed, before and after, on the three staged templates, plus the single-year templates for 04. State the machine and the number of repeats beside each timing. Where there is no gain, say so.
>
> D2. After merging master, run the comparison again if #3078 has landed, since it edits the same file.
>
> D3. No stored result, fingerprint, stamp or evidence hash moves. If one does, stop and tell me.
