<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 43 RAM metric set and the agreed availability metric

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 13
Size: M
Wave: W1
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Per block and per system: MTBF, MTTR, mean down time (repair plus logistic delay and spares wait), planned-maintenance downtime, inherent availability and operational availability.

One system availability metric is agreed (for example critical-load availability in percent, or downtime minutes per year) and defined once. It maps to LOLE and EUE. Issues 17, 20 and 21 read this metric, not their own.

## Acceptance

- Closed-form checks: inherent A = MTBF / (MTBF + MTTR) and the operational form with logistic delay (tests)
- The system metric on a series-parallel example matches a hand calculation
- The metric converts to and from LOLE and EUE on the template (test)
- Issues 17, 20 and 21 import the one definition (grep test: no second definition)
- The study-basis record (issue 40) can name the metric once it lands

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/occurrence.py`, issue 13's RBD module, `services/adequacy/metrics.py`, `services/study_chain/availability.py`

## Guided / Expert surfaces

- Guided: availability as one headline number with the target beside it
- Expert: per-block table of MTBF, MTTR, down time and both availabilities

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
