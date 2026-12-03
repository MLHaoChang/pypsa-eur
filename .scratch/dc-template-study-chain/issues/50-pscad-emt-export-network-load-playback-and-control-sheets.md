<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 50 PSCAD/EMT export: network, load playback and control sheets

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07, 26
Size: L
Wave: W4
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Extend the EMT pack beyond a source, a schedule and a parameter list:

- the network and the dispatch point in a form an EMT tool can build from (a builder script, or the raw and dynamic files for a translation tool);
- sub-second load playback windows (from 06 and 07) as time-series files;
- control-parameter sheets for battery converters in grid-following and grid-forming mode (PLL, current loop, droop, virtual inertia), the fuel-cell converter, and gas machines with governors;
- the shaft model needed for sub-synchronous cases.

## Acceptance

- The network export matches the chain's network (bus and branch count test)
- Load-playback files match the source series sample for sample
- Every sheet field has a unit; missing values are listed in `to_be_supplied.csv`
- The pack carries the chain fingerprint
- Existing EMT pack tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/handoff/emt_pack.py`, `emt_workbook.py`, new `gridspine/handoff/emt_network.py`

## Guided / Expert surfaces

- Expert: export contents and the to-be-supplied list
- Guided: part of the download in the dynamics step

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
