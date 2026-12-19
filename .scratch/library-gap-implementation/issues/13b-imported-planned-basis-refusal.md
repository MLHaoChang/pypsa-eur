<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-13b: An imported outage basis such as "EAF" is assumed FOR instead of refused

Status: ready-for-agent (needs a GK A plan GO before code)
Type: implementation
Priority: P2
Group: R5
Blocked by: 13
Gated: yes
Review: GK A
Source: GK A (61) plan verdict on LG-13, condition L6, pointing to GK A (59) 4 (2026-12-18).

## Problem

Typed input already refuses any basis other than FOR/EFORd: the `OutageBasis` schema (`models/schemas.py`) and `asset_health._validate_entry` both name the refused value (pinned by `tests/test_adequacy_lg13_reliability_evidence.py`, LG-13-02). A network loaded from a file (netCDF import, a PyPSA-Eur network) bypasses both. There, `services/adequacy/occurrence.py::resolve_outage_params` keeps the string and `validate_outage_params` only warns "assuming FOR", so the MC and COPT use an EAF/EUOF-type value (which includes planned or maintenance outage) as a forced rate. That breaks G13-1 and G13-2: planned outage would be counted next to `MCInputs.planned_out` windows.

## Constraints

- Changes saved-project behaviour: a project that runs today with such a basis would refuse. Needs a GK A plan GO before code (C5), and an owner question if saved projects are affected.
- The refusal must name the basis value and the asset, not reuse the "rate outside [0, 1)" message the engines' `OutageRateError` gives today.
- One owner of the rule (`occurrence.py`), so every consumer (copt, mc, eh_stages, link_supply, critical_feeders, the margin) refuses together.

## Acceptance (draft)

- An imported generator with basis "EAF", "EUOF" or "EFOR" is refused by name by COPT and MC; FOR, EFORd and unset still resolve as today.
- A saved project with only FOR/EFORd/unset bases is byte-equal in results.

## Triage (GK A (62), 2026-12-19)

Plan conditions for the GK A plan GO:
- B1: the refused set equals the typed OutageBasis schema's, from one list, owned by `occurrence.py`.
- B2: the plan surveys shipped templates, fixtures and the PyPSA-Eur import for a basis outside FOR/EFORd/unset. An owner question is needed only if a shipped template or a documented import produces one.
- B3: the refusal names the asset and the basis, and has a fail-closed test at each consumer's catching site (copt, mc, eh_stages, link_supply, critical_feeders, margin).
