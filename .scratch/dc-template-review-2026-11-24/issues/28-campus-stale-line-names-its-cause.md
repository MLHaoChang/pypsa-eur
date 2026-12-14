<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 28 The campus study's stale line says "run again" when a redraft is needed

Status: needs-triage
Review: UX
Size: S
Source: UX (49), from the DC 14 S3/S4 plan reviews

## What

CampusElectricalPanel `campus-results-stale` reads "The campus file or the project has changed since this run. Run the study again before using these numbers." After a campus layout edit (DC 14 S4), running again does not clear it: the layout pin stays stale until the campus file is drafted again (GK A (54) Q1), so the line sends the user round a loop. S4 puts the true next step only in the layout editor's save note.

## Acceptance

- The stale state says which input is stale (a backend field). The panel line uses rule (ag)'s words plus one cause sentence when the layout pin is the cause, e.g. "The campus layout changed. Draft the campus file again first."
- Tests per cause; a shot of the panel after a layout edit.
