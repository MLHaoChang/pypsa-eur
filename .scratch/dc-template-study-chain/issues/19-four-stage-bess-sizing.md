<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19 Four-stage BESS sizing

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 04, 07, 17
Size: L
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

One orchestrated sequence with one result table, run inside the sizing loop:

1. power, from `envelope_floors`/07 requirements and `split_storage`;
2. energy, from autonomy, ride-through and shifting;
3. inverter MVA, from `pcs_statcom.py` with the Q need at the POC;
4. availability, from `dc_backup.size_bess` string redundancy and the 17 availability.

Each stage states its binding driver.

## Acceptance

- Every stage's result is no lower than its own driver (tests)
- The table names the binding stage per quantity
- Load-side and generation-side units (04) are sized separately
- Adds its typed chat read tool over the BESS requirement table (DC chain 38 ruling, GK B (95))

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/adequacy/bess_four_stage.py`, `sizing_loop.py`, `dc_backup.py`, `pcs_statcom.py`, `split_storage.py`

## Surfaces

- Guided: "Battery size and why" rows
- Expert: The full table and drivers

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

### Plan (2026-12-17): three PRs under PR-SIZE-1

1. Engine (GK A): `services/adequacy/bess_four_stage.py` plus a hook in `sizing_loop_runner.py` that adds the table as `out["bess_requirement"]`. No cut, no LP row: template results unchanged.
2. Read route and a typed chat read tool over the table (DC chain 38 ruling). Needs its own plan message.
3. Guided "Battery size and why" rows and the Expert table (UX 2). Needs its own plan message.

### GK A (57) plan GO on PR 1, with conditions

- F1: where a required P, E or MVA is above what the solved network holds for that role group, the table shows both values and names the shortfall. The follow-up "requirement above the LP → floor cut" is its own issue, named in the PR body.
- F2: the string block's K-of-N availability is a subsystem value: its own key and label ("BESS string availability (subsystem)"), never `METRIC_KEY` or "critical-load availability". The table says that meeting the site target at the subsystem is a necessary floor, not an allocation; `metric_ref` is cited, never redefined.
- F3: the per-string reliability fed to `rbd.KofN` carries a labelled source (measured, datasheet, assumed or placeholder), never a bare literal. With no issue 17 target or no per-string input, stage 4 reads "not sized" with its reason.
- F4: MVA_final = max(stage-3 MVA, sqrt(P_final² + Q_poc²)); E stays at least P_final × min_hours. A literal test where stage 4 binds P, E and MVA.
- F5: every energy driver states its basis; a nameplate `e_nom` is converted to usable with the store's `e_min_pu`/`e_max_pu` before the max (tested).
- F6: a "both" unit is listed in each group with that group's drivers; there is no cross-group total. An unknown role raises.
- F7: the table enters no digest, study basis, record basis or loop fingerprint (test: existing outputs byte-identical with and without the hook). A `BessFourStageError` in the hook is `{"refused": reason}`, the loop result otherwise unchanged (tested).
- F8: a quantity with no driver reads "not sized", never 0. NaN, inf and negative each refused, each tested.
- F9: mutants on `bess_four_stage.py` and on the hook's lines; survivors in the PR body.
