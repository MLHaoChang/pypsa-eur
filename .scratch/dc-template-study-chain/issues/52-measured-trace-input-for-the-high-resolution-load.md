<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 52 Measured-trace input for the high-resolution load

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: GK B
Blocked by: 06
Size: S
Wave: W2
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Let issue 06 take an uploaded measured load trace in place of, or to calibrate, the synthetic series. `adequacy/spectrum.py` already parses traces. The measured series is stored with provenance and the sampling interval, and the synthetic generator's step size and oscillation settings can be fitted to it.

## Acceptance

- A trace upload replaces the synthetic series in the template run (test)
- Calibration moves the synthetic spectrum toward the trace's band energy
- A trace with bad sampling or gaps is refused with a reason
- Provenance shows "measured" in the ledger
- Issue 06 tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/study_chain/hires_load.py` (from 06), `services/adequacy/spectrum.py`

## Guided / Expert surfaces

- Guided: "Use my measured data" on the load card
- Expert: trace upload and fit parameters

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
