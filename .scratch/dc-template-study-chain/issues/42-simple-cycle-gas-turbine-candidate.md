<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 42 Simple-cycle gas turbine candidate

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02 (same pack files; merge after)
Size: S
Wave: W1
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A simple-cycle gas turbine (open-cycle, including aeroderivative) as a planning candidate, separate from the reciprocating gas genset and from the combined-cycle unit of issue 02. Owner decision DC-CHAIN-SCGT: "simple-cycle gas" means a gas turbine.

The defaults row and template candidate carry start time, minimum stable load, ramp, and a part-load heat rate, each with source and currency year. It uses the committable-unit machinery issue 02 adds.

## Acceptance

- The candidate appears in the template catalogue and can be picked in a plan
- Start time, minimum load, ramp and heat rate reach the LP (test reads the built network)
- A plan with the candidate commits and ramps within its limits (small dispatch test)
- Every new defaults row has a source and currency year
- The gas-genset and CCGT tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

defaults pack (`services/library/defaults_pack`), `eh_datacenter` template, `solver/fuel_curve.py`

## Guided / Expert surfaces

- Guided: listed as "gas turbine, simple cycle" among the candidate picks
- Expert: full parameter row in the catalogue

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
