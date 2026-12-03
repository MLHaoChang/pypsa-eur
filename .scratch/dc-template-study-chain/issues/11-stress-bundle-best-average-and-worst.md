<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 11 Stress bundle: best, average and worst

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 10
Size: M
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D7
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

From the clustered year plus `adequacy/stress.py` parametric scenarios (heatwave, dark still week), build three named members by sample-average or quantile selection on net load and renewable yield. Each member gets a probability and a time base.

## Acceptance

- The members are ordered by net-load severity
- The probabilities sum to 1
- A member is reproducible from its seed
- The template's `adequacy_stress_scenarios.json` gains the bundle defaults

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/stress.py`, `project_templates/eh_datacenter*/adequacy_stress_scenarios.json`

## Surfaces

- Guided and Expert: Via 12

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

Scope as built: `services/adequacy/stress_bundle.py` builds the bundle; `stress.py` holds the sidecar's `bundle` block (`load_bundle_config`, kept by a scenario save) and the shared generator rule. Nothing reads the bundle in a solve yet: 12 shows it, 31 forks it. Profiles-kind scenarios are not sampled and are named in the bundle's notes. An event may hit any month (no season).

## Comments

- GK A (43), plan GO with conditions:
  - C1: the renewable series and the day grid reuse the class-C mutation's generator rule and issue 10's day grid; a test that a unit outside the mutation is outside the series.
  - C2: weights in the year's real days and hours (leap year, non-hourly steps); partial months, multi-period networks and steps that do not divide a day are refused by name.
  - C3: the event rules are defined and tested: the first hit in registry order wins; `event_days` is clamped to the month; the multipliers ride on the stressed day only.
  - C4: ties in severity break by sample index; a fixed seed pair's difference is pinned.
  - C5: every bad setting is refused by name.
  - C6: the block moves nothing else: write_sidecars changes only the two data-centre stress sidecars; the scenario route and the network input fingerprint are unchanged.
  - C7: a scenario load and save leaves the sidecar byte-equal.
  - C8: mutants, with survivors listed in the PR.
