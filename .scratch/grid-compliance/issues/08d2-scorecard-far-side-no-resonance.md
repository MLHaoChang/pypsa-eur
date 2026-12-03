<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-08d2 The scorecard reads a far-side "no series resonance in the band" run

Status: done
Model: claude-opus-5-5
Review: GK A
Blocked by: `.scratch/dc-template-review-2026-11-24/issues/05c-peak-uplift-assumes-training-shape.md` (DC 05c edits `grid_readiness.py`)
Size: S
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2)
Owner decision: GC-SCOPE-1, GC-TEXT-1
Likely files: `pypsa-gui/backend/services/adequacy/grid_readiness.py` (`_subsync_row`), `pypsa-gui/backend/tests/test_grid_readiness_ssti.py`

**Confidentiality (GC-TEXT-1).** Cite only the public grid code (SAGC / TRGC by SE / NGSA) and generic engineering.

## Why

Split from GC-08d (its third "done when" bullet) so GC-08d stayed out of DC 05c's live file. A run whose
only series rows are the far-side rows `ssti_screens_campus` writes when a series capacitor's scan finds no
crossing in the band (verdict `clear`, no f_er, no margin) has a `clear` screen, but `_subsync_row` finds no
judged row (`subsync_judged`) and reads unknown with "The run wrote no torsional margin for a series
resonance".

## Done when

- Such a run says on the scorecard that no series resonance lies in the scan band (naming the band and the
  capacitor(s) scanned, from the row's note), instead of "The run wrote no torsional margin".
- A test pins that row's verdict and note; a run with no series rows at all still reads unknown.

## Comments

**2026-12-03.** Split from GC-08d on the coordinator's option A.

**2026-12-03.** Triaged ready-for-agent by the coordinator (blocker DC 05c #2299 merged). Built on
`claude/gc-08d2-far-side-no-resonance`: `_subsync_row` passes when every series row is a band row (clear, no
f_er, no margin) under a clear run, its note the rows' own notes; tests in `test_grid_readiness_ssti.py`.
