<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 46 DC-load power-quality emissions and check

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 40, 06
Size: M
Wave: W2
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Emission inputs for the DC load: harmonic current spectra (rectifier and power-supply stages, UPS, cooling drives) and flicker or voltage-fluctuation from fast load steps. They are checked at the point of connection against the limits in the study-basis record (issue 40), using the existing harmonic, flicker and TDD screens. Filter design stays out of scope.

## Acceptance

- Template emission set gives a pass or fail per limit (test)
- A step from issue 06 gives a Pst value that matches the flicker screen's own result
- A limit tightened in the record flips the verdict
- Defaults carry a source; unsupplied spectra are listed as data gaps
- Existing static-screen tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/static/harmonics.py`, `flicker.py`, `current_tdd.py`, `services/adequacy/flicker_inputs.py`, new `services/study_chain/pq_check.py`

## Guided / Expert surfaces

- Guided: "Power quality at the connection" card, pass or fail with the worst limit
- Expert: emission table, limits, margins

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
