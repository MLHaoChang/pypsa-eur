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

- GK A (43), plan GO with these conditions (verbatim; inherited by GK A (44)):
  - C1 (reuse, don't copy). R(t) membership calls the same helper `_parametric_mutate` uses (extract it if it's inline), and the day grid calls issue 10's `_monthly_linked` grid code. No second copy of either rule. A test that a unit excluded from the parametric mutation is also excluded from R(t).
  - C2 (an exact time base). Weights are in the year's real days and hours (snapshot weightings, a leap year, non-hourly steps); no literal 365 or 8760, apart from the stated frequency convention f·month_days/365, which you name in the docstring. A partial month, a multi-period network, or a step that doesn't divide a day is refused by name, as _monthly_linked does. Run the hourly-assumption audit.
  - C3 (the event rules are fully defined). Define and test: two or more events hitting the same month (pick one deterministically, or combine; state which); event_days ≥ month_days (clamp or refuse, stated); and the multipliers applied to the stressed day only.
  - C4 (deterministic selection). Quantile and bin selection breaks ties on severity by sample index. Test it. The "different seed" test asserts a known difference for a fixed pair of seeds, not "may differ".
  - C5 (validation). load_bundle_config refuses, by name:
    - an unknown method;
    - quantiles not strictly increasing in (0, 1);
    - probabilities negative, non-finite, or not summing to 1 within 1e-9;
    - samples outside [1, a stated cap];
    - an event_days that isn't an integer in [1, 28];
    - a non-integer seed.
    All floats are Finite. A malformed bundle block reads as one named problem, never a silent default and never a 500.
  - C6 (no hidden coupling). The bundle block is read by nothing yet, so it must not move anything:
    - `_network_input_fingerprint`, the investment-case digest and the stress results' evidence or config hash stay identical for both DC templates and for a project without the block. Pin it.
    - The class-C sweep's output stays byte-identical.
    - write_sidecars, run per TEMPLATE_META id, changes only the two DC templates' stress sidecars. List every file that changes.
  - C7 (save round-trip). save_scenarios keeps the bundle block byte-equal through a load/save of the other fields. Test it.
  - C8 (mutants). Run mutants.py on stress_bundle.py and the stress.py plumbing, and list the survivors in the PR body. The event probability, the split weights, the severity max(·, 0), the quantile pick and the tie-break must each be killed.
  - Out of scope is accepted (UI 12, forks 31, profile-kind scenarios named in the notes). Public SAGC and generic engineering only (SAGC-1).
