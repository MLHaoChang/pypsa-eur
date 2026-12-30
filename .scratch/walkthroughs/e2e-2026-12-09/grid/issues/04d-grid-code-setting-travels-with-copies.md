# A fork, Save-As or snapshot drops the project's grid code

Status: needs-triage; partly done (#3156), checked 2026-12-30; left: The grid code now travels with copies and scenarios, but saved snapshots still do not carry it.
Severity: minor
Area: grid (follow-up to GRID-04, #2479)

## What happens

`campus_electrical/grid_code.json` (the project's grid code, GRID-04) is in `services/project_contents.TABLE` with the rest of the campus study, carried by the bundle only (`routers/projects.py` reads the CAMPUS group for BUNDLE alone). The grid-compliance tracker (`grid_compliance/`) travels with every copy.

So a fork, Save-As or snapshot restore of a project set to SAGC/TRGC keeps the tracker records but loses the set code. The copy's grid code then comes from the last run or the default. If it lands on EU RfG, the chain reads "Kept from before the grid code was a project setting" (GRID-04b) instead of being in force.

## Done when

The grid code travels with the tracker: carried by bundle, Save-As, fork and snapshot. A test copies an SAGC project each way and finds the chain in force with basis `grid_code`. A published profile the setting names, and which the copy does not carry, reads `missing` (G4-2) rather than silently falling back.

## Comments

2026-12-22: Save As, Save a Copy and a scenario carry it now, with the rest of the grid study (engine finding E7-05, `services/campus_copy.py`). Open: the snapshot (`.scratch/copies-carry-grid-study/issues/02-snapshots-leave-the-grid-study-out.md`).
