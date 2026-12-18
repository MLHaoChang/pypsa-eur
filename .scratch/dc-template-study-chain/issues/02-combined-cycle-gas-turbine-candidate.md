<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 Combined-cycle gas turbine candidate

Status: done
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

## Comments

GK A (42) plan GO, 2026-12-03 08:32Z, relayed verbatim by GK A (43):

- C1: for PyPSA 1.1.2, weight only the start/shut-down/stand-by costs it leaves unweighted, with PyPSA's own marginal-cost weighting (multi-period discount included). One parametrised test per cost type: the objective equals a hand-summed literal on 2 snapshots with weights [1, 3], plus a 2-period case.
- C2: one helper (`weighted_start_cost_term` plus its reader twin) serves the LP term, the results readers and process_template_rules. The refusal and warning drop only for units the term covers; a start cost on an uncovered unit is still refused (tested).
- C3: the term lives in build_lp_chain, so the sizing loop (including tsam reduced rounds) and the intent comparison get it too. Test that a loop round's objective carries it.
- C4: ramp_limit_start_up derived from the hot start must be ≥ p_min_pu (0.40) with 1-h snapshots. Pin the literal and assert the inequality.
- C5: the no-load fuel and CO2 terms use p_nom_mod × status. Test with p_nom_max = 2·p_nom_mod: two modules on gives twice the no-load fuel. Run-hours readers count module-hours and say so.
- C6: the pack bump 10-26 → 12-03 gets a native byte-identity check per TEMPLATE_META id, listing every file that changes; only stamps may move outside eh_datacenter(+staged). An old-pack project doesn't go stale or change its investment-case digest on read.
- C7: hot start 0.5 h, start cost and min-load efficiency 0.50 are "assumed" ledger rows with reasons. The warm/cold rows are ledger only and say PyPSA has no state-dependent start.
- C8: mutants on fuel_curve.py and process_uc.py, with (w−1) and the p_nom_mod no-load term each killed, and a before/after table for both DC templates in the PR body.

Deviation from C4: no ramp or start-ramp limit is set (see PR #2310).
