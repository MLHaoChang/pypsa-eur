<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 17 Availability exchange with planning and dispatch

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 13, 01
Size: M
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

RAM results become `constraints_out` (section 2.4): firm-capacity floor, block derates, availability target as a check with a lever. This extends `adequacy/coupling.py` and `frontier.py` so the planning LP and dispatch read the same numbers.

## Acceptance

- Raising the availability target raises the firm floor and the solved capacity (test)
- A derate reaches dispatch `p_max_pu`
- Every exchanged number cites its RAM run

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

The availability figure is the agreed metric from issue 43: import it from `services/study_chain/availability.py` (`AGREED_METRIC`, `lole_hours`, `eue_mwh` and the inverses); `tests/test_study_chain_availability.py` fails on a second definition.

`services/adequacy/coupling.py`, `frontier.py`, `services/study_chain/record.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
