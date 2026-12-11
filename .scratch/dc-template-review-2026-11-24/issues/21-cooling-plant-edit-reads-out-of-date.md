<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 (DC 13c) An edited cooling plant reads "Out of date", not "Run the study"

Status: needs-triage
Model: claude-opus-5-5
Review: GK A + UX
Blocked by: none
Size: S
Source: DC 13 S2b, UX (45) on the plant inputs marker
Severity: minor

## Problem

A plant-only change on `PUT /api/campus-electrical/{name}/dc-load` rewrites the cooling series and
clears the solve (`clear_dispatch`). The plant's read route then returns `run_state: null`, and the flow
reads the optimisation as `not_run` (no dispatch), not `stale`
(`backend/tests/test_dc_cooling_plant_ui_states.py`). So the section-5 results block, which uses the
flow's stale flag (`useStaleRunKinds`) to tell an edited project from a never-solved one, shows the
not-run line ("Run the optimisation to see PUE and water use") after an edit. Review-ux (ag) wants
"Out of date: the inputs changed after the last run. Run again to see the figures." there.

## Acceptance criteria

- [ ] After a solve, a plant-only edit leaves a marker the flow reads as stale for the optimisation
      (or the plant route reports it), with no change to what the edit clears.
- [ ] The S2b block then shows the out-of-date sentence (its test `after an edit that withheld the
      figures` already pins the frontend side), and the backend test above is updated to the new word.
- [ ] A project never solved still reads the not-run line.
