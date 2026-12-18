<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 SSTI and sub-synchronous limits feed load-side sizing

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07, ../../grid-compliance/issues/08d-subsync-modes-outside-band.md
Size: M
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The `gridspine/static/ssti_uif.py` and `subsync_scan.py` results give a power-oscillation limit per frequency band. The 07 filter is shaped to respect it, and a sizing-loop forward check proposes a BESS power or filter cut when it cannot. This reuses the spectrum input (`.scratch/asset-sizing-loop/issues/09`).

## Acceptance

- A load with a step frequency inside a torsional band fails before smoothing and passes after (test)
- The cut appears in the loop's history with its source

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/sizing_loop.py`, `services/solver/load_smoothing.py`, `gridspine/static/ssti_uif.py`

## Surfaces

- Guided: One line in step 2 ("shaped to avoid shaft oscillation")
- Expert: Band table

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

**2026-12-18 audit (still open).** Missing: the sizing-loop forward check that cuts BESS power or the filter (`sizing_loop.py`, `load_smoothing.py` have no ssti/subsync references; `static/ssti_uif.py` and `subsync_scan.py` exist), the test where a step inside a torsional band fails before smoothing and passes after, and the cut recorded in the loop history with its source. No PR yet.
