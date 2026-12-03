<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 Smoothing controller, smoothed series and BESS schedule

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 06, 04
Size: L
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A load-side BESS controller (ramp-rate limit, low-pass or band filter, SOC recovery) run on the 06 windows. Its outputs are the smoothed POC series, the BESS power and SOC trajectory, and a "BESS operating requirements" table (MW, MWh, C-rate, SOC band, equivalent cycles per year, max ramp seen at the POC). These reconcile with `envelope_floors` (they replace its closed-form floors when present). The hourly smoothed series becomes the POC load for stage 3.

## Acceptance

- The POC ramp stays below the limit in every window (test)
- Requirements are at least the envelope floors or the difference is explained
- The schedule is exported as CSV

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/solver/load_smoothing.py`, `services/solver/envelope_floors.py`, `models/envelope_floors.py`

## Surfaces

- Guided and Expert: Via 09

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
