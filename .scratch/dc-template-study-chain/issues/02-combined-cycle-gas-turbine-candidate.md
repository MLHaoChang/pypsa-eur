<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 Combined-cycle gas turbine candidate

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: none
Size: M
Wave: W0
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D4
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A CCGT row in the defaults pack (CAPEX, FOM, VOM, heat rate at full and part load, min stable load, start cost, hot/warm/cold start times, ramp; a currency-year-tagged source) and an extendable committable CCGT in `eh_datacenter` and `_staged`. Depth per owner decision DC-CHAIN-D4.

## Acceptance

- A template solve with the CCGT on picks it when gas price and hours favour it (test)
- The min-load and start-cost rows are active under UC
- The CO2 per MWh_el follows its efficiency (DC 03 path)
- Ledger rows are marked assumed

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

Library defaults pack, `project_templates/eh_templates.py`, `eh_datacenter*/eh_template.json`, `services/solver/process_uc.py`

## Surfaces

- Guided: Candidate tick in step 1
- Expert: Full catalogue entry

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
