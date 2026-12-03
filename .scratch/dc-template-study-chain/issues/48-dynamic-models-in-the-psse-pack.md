<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 48 Dynamic models in the PSS/E pack

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02, 42
Size: L
Wave: W2
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Extend the .dyr writer so the pack can describe the assets of a gas-fired, battery-backed microgrid:

- gas-turbine and combined-cycle governors (GGOV1-class, with a steam-turbine lag for the combined-cycle unit);
- modern exciter and power-system-stabiliser records;
- WECC grid-forming records (REGFM-class), with the connection-order check done before they are written;
- a fuel-cell converter record, using the generic converter set;
- a DC load model, with a constant-power electronic share.

Parameters come from `templates/unit_params.py` with a source. Unknown order or fields are refused, not guessed.

## Acceptance

- Each record type writes and parses back to the same parameters (round-trip test)
- A unit without parameters is listed as missing in the README, not defaulted silently
- Grid-forming record order is checked against the public model documentation in a test
- The existing records are unchanged (golden test)
- Every parameter set cites a source or is marked as a placeholder

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/handoff/dyr_writer.py`, `templates/unit_params.py`, `wecc_generic.py`, `campus_bundle.py`

## Guided / Expert surfaces

- Expert: model assignment per unit in the case view
- Guided: a list of which units have a model and which are placeholders

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
