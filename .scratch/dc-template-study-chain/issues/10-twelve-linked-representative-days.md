<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10 Twelve linked representative days

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: none
Size: L
Wave: W0
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D5
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A `monthly_linked` mode in `time_aggregation_service`: one representative day per month (medoid by default), weighted by the days in that month. The days are chained in calendar order with inter-period SOC linkage: the end SOC of day m feeds the start of day m+1, with an intra-day SOC superposition so seasonal storage is not forced cyclic per day. It runs on 288 snapshots.

## Acceptance

- On the template, the storage throughput and annual cost over 288 h are within a stated tolerance of 8760 h (test, tolerance in the spec)
- The SOC continuity constraint is tested
- The mode is selectable for planning and for the sizing loop's inner rounds

Scope as built (GK A plan condition C4): the time base is selectable for the sizing loop's inner rounds (`reduce_year`), which is the planning loop of the DC chain; the project's plain single-run solve does not read it, and rolling, myopic and SCLOPF projects are refused with it. The Expert control (method, linkage on or off) lands with 12; the three `lf_*` fields are API-only until then.

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/time_aggregation_service.py`, a new `services/solver/linked_periods.py`

## Surfaces

- Guided: None (feeds 12)
- Expert: Method, linkage on or off

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
