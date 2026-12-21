<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 Size harmonic filters, not only screen harmonics

Status: done (PR1 engine #2850; PR2 schedule and service #2885; PR2b RAW and DGS exports #2909, PSCAD listed as not exported because no public source names its filter component; PR3 UI #2910)
Model: claude-opus-5-5
Review: GK A
Blocked by: grid-compliance 01e
Size: L
Source: DC template review 2026-11-24 (`../README.md`). Stage 5.
Severity: major

## Problem

Harmonics are screened, never fixed: the IEEE 519 TDD row (`services/adequacy/grid_readiness.py` `_tdd_row`, `RULE_TDD`), the IEC 61000-3-6 harmonic row (`_harmonic_row`) and the impedance scan with a resonance clearance (`gridspine.static.harmonic_scan`, `campus_electrical_service.py:283-309`, `pages/CampusHarmonicScanSection.tsx`). No code sizes a filter: no `harmonic_filter`, tuned or C-type branch kind, no Mvar/tuning-order/Q-factor output (grep of `services/` and `gridspine/`). A failing TDD row ends in a red cell with no remedy, and filter cost is absent from the capex.

## Acceptance criteria

- [x] A filter design step for a failing TDD or resonance row: candidate single-tuned (and C-type for low orders) banks at the PoC or MV bus; for each, the fundamental Mvar (counted in the reactive balance with the STATCOM, AS-05), tuning order detuned below the target harmonic, Q factor, the capacitor's voltage/current/kvar duty per IEEE 18 / IEEE 1531, and the resulting TDD and scan.
- [x] The scan re-runs with the filter in place and shows the shifted parallel resonance against the clearance.
- [x] The chosen filter is an equipment row with capex (library row, marked assumed) and enters the exports (RAW fixed shunt / DGS ElmFilt / PSCAD), see 09.
- [x] Engine test against a hand-calculated single-tuned filter.

## Likely files

`gridspine/static/` (scan), `services/campus_electrical_service.py`, `services/adequacy/grid_readiness.py`, `services/library/defaults_pack/`, `pages/CampusHarmonicScanSection.tsx`.

## Comments

- 2026-12-18, builder (PR1 plan GO from GK A (58), with conditions F1–F9).
  - **Slices** (PR-SIZE-1):
    - PR1 is the engine: `gridspine/static/harmonic_filter.py`, the optional `filters` / `transfer_by_poc` / `fixed_shunts` arguments and `campus_study.harmonic_filter_campus`.
    - PR2 (GK A) adds a `harmonic_filter` library row with assumed capex, the equipment-schedule row, RAW fixed shunt / DGS ElmFilt / PSCAD, and the service running the step after the scan and exposing it in the results. PR2's reader gets its own freshness basis for the four CSVs (GK A F8).
    - PR3 is the UI.
  - **Branch sets.** A single bank cannot clear a spectrum that fails several orders, so a candidate is a set: one branch on each of the n lowest triggered orders (n up to 4), the total Mvar split equally. The C-type option replaces the lowest branch when it is at most the 5th.
  - **Without `harmonic_spectrum`** (no template sets it):
    - A unit with a `harmonic_source` takes the demo spectrum, and every filter row says "demo spectrum".
    - With no input at all, IEEE 519 is unknown. Without a flagged resonance the step reads "not evaluated" with the screen's reason.
    - A flagged resonance still drives a design.
  - **UX (54) standing rules for PR3:**
    - Say whether the block is hidden or one line when nothing fails; if hidden, nothing on screen points to it.
    - Figures right-aligned in monospace, units in the headers, one money notation.
    - The scan's verdict words, no engine keys or note strings.
    - A chosen-row marker with a key, not colour alone.
    - The "Assumed" chip from ISLAND_SOURCE_WORDS with a key line.
    - An overlay legend naming "without filter", "with filter" and the clearance line; one axis unit; a key in the snapshot caption.
    - Say whether Guided shows the block.
    - Shots: scan passes, TDD fails and resonance flags, in Guided and Expert, light and dark, `.small` copies only.

- 2026-12-18, builder (PR2 plan GO from GK A (59), with conditions W1–W8, verbatim).
  - W1 Indicative never builds. Only a "chosen" set reaches the equipment schedule, capex totals and every export. A run whose best is "unknown" (indicative, fundamental-only) emits no schedule row and no export element. Its rows are shown with their notes only. Test it.
  - W2 Defaults pack: `harmonic_filter` lands in a new pack version, never as an in-place edit. Previous versions' rows stay byte-equal, with a pin test. The PR lists the unpinned callers of `load_defaults_pack()` (AS-02). The money year is stated; `assumed` carries its source note.
  - W3 C2 in the schedule: show its V and Mvar with `C2_SPEC` verbatim (sized by the screen, assumed, not a verified C2).
  - W4 Exports: RAW: the fixed shunt is the chosen set's fundamental Mvar at nominal U, with a note that harmonic behaviour is not represented in RAW. DGS (ElmFilt) and PSCAD: every attribute name and every filter-type code must come from public documentation, cited. An unverified attribute lists that element as unmapped; it never guesses and never refuses the whole file (GK A2 (10)). The C-type is pinned only if two independent public sources agree on its layout. Otherwise it is carried by name and reported as not exported (GK A (56) 2). Writer→reader round-trip through the repo's DGS importer (GK A2 (4)). Refuse up front or stage, so no bundle is left half-written (GK A2 (10)). Exported text cites the engineering basis, never a GK reference (GK A2 (7)).
  - W5 Service stage: It reads this run's own scan and TDD results, never an earlier run's. A stage failure stores a named error state, never "no filter needed" or "not evaluated" for a reason it doesn't have (GK A (48) G4-2). The run still completes. Its outputs are staged in a unique directory and swapped in (GK A2 (7)). A rerun with different inputs deletes the previous filter CSVs first (GK A (50) 2).
  - W6 Freshness: Three-valued: fresh, stale or unknown (GK A (49) 5). The basis records the effective inputs the engine reads: the scan and TDD inputs, plus Sk, I_L, the unit spectra, f_hz, limit_h and the candidate settings (GK A (52) 2). A missing or unparseable record reads stale (GK A (54) 2). The filter never enters `_network_input_fingerprint`, because the LP doesn't read it (GK A (41)). Test that changing each basis input flips it.
  - W7 If a route or chat tool is added, run the route test set at the trial merge: `test_route_chat_disposition`, `test_project_route_acl_policy`, `test_write_surface_lock_policy`, `test_golden_coverage`.
  - W8 Mutants on each changed service and export module. List survivors with a kill test or an equivalence reason. "No fixture reaches it" is not a reason.
  - Split (GK A (59) GO, confirmed by GK A (60)): PR2 covers W1–W3, W5, W6 and W8; the exports (W4) move to PR2b.
  - W9 (GK A (59), verbatim): between PR2 and PR2b, the schedule shows a chosen filter that the RAW, DGS and PSCAD bundles silently leave out. While that gap is open, any export of a run with a chosen set carries a note: "harmonic filter (chosen set, N branches, Q Mvar) not exported in this format". Test it, and PR2b removes the note format by format. Record W9 in the issue with the others.
