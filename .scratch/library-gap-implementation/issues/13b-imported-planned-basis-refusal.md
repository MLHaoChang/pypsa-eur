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

## Comments

GK A (62) plan GO (2026-12-19), conditions recorded verbatim:

> E1. Caller sweep for the subclass (GK A (58) 1). OutageBasisError(OutageRateError) reaches every `except OutageRateError` handler. List each handler in the PR body (git grep) and show its branch surfaces the basis message unchanged. None may rewrite it to the "rate outside [0, 1)" text or read it as "no data". Add a test through at least one real route showing the 422 body names asset and basis.
>
> E2. Same reading as the typed path. Before the check, the import path normalises a basis exactly as the typed schema does. Test that "for", " FOR", "EAF" and "" give the same outcome as OutageBasis (accepted, refused or unset). NaN, None and "" read as unset, as today. Pin the unset case with a netCDF round trip, since that is where NaN appears.
>
> E3. Schema bytes: with `OutageBasis = Literal[VALID_BASES]`, the generated JSON schema and OpenAPI enum must be byte-equal to master's (same values, same order). Run the route, golden and parity checks that cover schemas.py at the trial merge.
>
> E4. Byte-identity: the FOR/EFORd/unset COPT, MC and margin results are pinned against literal values captured on master, or master's function, never the same code run twice (GK A (32) 4).
>
> E5. Margin and critical_feeders follow their existing gates (excluded and not credited; fail-closed at q=1), and each surfaces the same named reason, asset and basis, in its emitted line or row (GK A (60) 5). Add one test per site.
>
> E6. rbd.py and sweep.py: a follow-up is accepted, but file its issue file in this PR and name it in the PR body, because today they silently use an EAF-type value as forced. If adding `basis_refusal` at those two reads is under about 30 lines with tests, do it here instead. Your call; say which.
>
> E7. Mutants: run mutants.py on occurrence.py and each touched gate, and hand-mutate each gate (basis check removed, check after the rate gate, base-class catch). Each refusal test must fail for its own guard, not a downstream one (#807). List survivors with a killing test or an equivalence argument.
