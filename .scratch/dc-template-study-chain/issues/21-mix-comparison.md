<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 Mix comparison

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A + UX
Blocked by: 19, 20
Size: M
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Three or more candidate mixes (gas SC-heavy, CC + BESS, fuel cell + PV + BESS, and the solver's free choice) as study forks. They are ranked by `option_ranking.py` on total cost, availability, CO2 and CFE, and the DC 01 front is shown for the chosen mix.

## Acceptance

- The ranking is stable under seed
- Each mix shows availability from 13 and cost from 20
- Adds its typed chat read tool over the mix comparison (DC chain 38 ruling, GK B (95))

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

The availability figure is the agreed metric from issue 43: import it from `services/study_chain/availability.py` (`AGREED_METRIC`, `lole_hours`, `eue_mwh` and the inverses); `tests/test_study_chain_availability.py` fails on a second definition.

`services/study/option_ranking.py`, `forks.py`, frontend `GoalCard`/front

## Surfaces

- Guided: "Which mix" with a recommended pick
- Expert: All mixes and filters

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
