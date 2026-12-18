<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 Size harmonic filters, not only screen harmonics

Status: ready-for-agent; PR1 (engine) open; left: PR2 (equipment, exports, service), PR3 (UI)
Model: claude-opus-5-5
Review: GK A
Blocked by: grid-compliance 01e
Size: L
Source: DC template review 2026-11-24 (`../README.md`). Stage 5.
Severity: major

## Problem

Harmonics are screened, never fixed: the IEEE 519 TDD row (`services/adequacy/grid_readiness.py` `_tdd_row`, `RULE_TDD`), the IEC 61000-3-6 harmonic row (`_harmonic_row`) and the impedance scan with a resonance clearance (`gridspine.static.harmonic_scan`, `campus_electrical_service.py:283-309`, `pages/CampusHarmonicScanSection.tsx`). No code sizes a filter: no `harmonic_filter`, tuned or C-type branch kind, no Mvar/tuning-order/Q-factor output (grep of `services/` and `gridspine/`). A failing TDD row ends in a red cell with no remedy, and filter cost is absent from the capex.

## Acceptance criteria

- [ ] A filter design step for a failing TDD or resonance row: candidate single-tuned (and C-type for low orders) banks at the PoC or MV bus; for each, the fundamental Mvar (counted in the reactive balance with the STATCOM, AS-05), tuning order detuned below the target harmonic, Q factor, the capacitor's voltage/current/kvar duty per IEEE 18 / IEEE 1531, and the resulting TDD and scan.
- [ ] The scan re-runs with the filter in place and shows the shifted parallel resonance against the clearance.
- [ ] The chosen filter is an equipment row with capex (library row, marked assumed) and enters the exports (RAW fixed shunt / DGS ElmFilt / PSCAD), see 09.
- [ ] Engine test against a hand-calculated single-tuned filter.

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

