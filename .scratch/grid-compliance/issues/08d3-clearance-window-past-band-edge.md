<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-08d3 In-band torsional modes whose clearance window crosses a band edge

Status: needs-triage
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: S
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)
Owner decision: GC-SCOPE-1, GC-TEXT-1
Likely files: `gridspine/static/subsync_scan.py`, `gridspine/drivers/campus_study.py`

**Confidentiality (GC-TEXT-1).** Cite only the public grid code (SAGC / TRGC by SE / NGSA) and generic engineering.

## Why

GC-08d names a mode outside the scan band [5, f0 − 5] Hz as not judged. A mode inside the band but within the
torsional clearance of an edge (e.g. 5.4 Hz with a 1 Hz clearance) is still partly blind: a series resonance whose
complement lies between the mode − clearance and the edge is outside the scan, so a margin below the clearance
there is never found, and the row can read clear. Filed from GK A2's review of #2300 (GC-08d).

## Done when

- A mode whose [mode − clearance, mode + clearance] window crosses a band edge is named on the series rows and in
  the screen's notes with the part of the window the scan does not cover, and a clear row does not pass on it
  (or the gatekeeper rules a lighter treatment in the plan).
- A test pins the note literally at both edges, and a mode whose window stays inside the band changes nothing.

## Comments

**2026-12-03.** Filed from GK A2's review of #2300 (GC-08d), nit 3.
