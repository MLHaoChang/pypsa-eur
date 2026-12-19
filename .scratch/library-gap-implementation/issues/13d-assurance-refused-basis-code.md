<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-13d: The COPT assurance check reports a refused outage basis as "unusable_outage_rate"

Status: ready-for-agent
Type: implementation
Priority: P3
Blocked by: 13b (#2944)
Gated: yes
Review: GK B
Source: GK A (62) N1 on #2944 (LG-13b), repeated by GK A (63) (2026-12-19).

## Problem

`harness/copt_calculations.py:146` (`source`) maps any `ValueError` from `fleet_and_residual` to the refusal code
"unusable_outage_rate". After LG-13b, that includes `OutageBasisError`, whose message names the asset and the basis
(e.g. "g (basis 'EAF')"). The assurance check stays refused, but it reports a rate code and loses the basis, so a
user asking via chat sees an outage-rate reason for what is a basis refusal.

## Acceptance (draft)

- An `OutageBasisError` maps to its own refusal code (e.g. "unusable_outage_basis"), carried in the harness
  REFUSALS set, the metric-ledger fragments (`tests/assurance_acceptance/metric_ledger.d/copt-screening-*.json`
  "Refusals:" lists) and the assurance test (`tests/test_copt_assurance.py`).
- A rate outside [0, 1) still maps to "unusable_outage_rate".
- Per GK A (62) ruling 2, every handler of the parent error is checked for the text that reaches the user.
- GK B (106)'s conditions, verbatim:
  1. `except OutageBasisError` comes before the `ValueError` handler in `copt_calculations.source`, mapping to "unusable_outage_basis". The test drives the real `fleet_and_residual` with a network whose generator has a refused basis (e.g. 'EAF'), never by patching the function to raise (GK B (100), first ruling). A second test does the same with a rate of 1.0, which still gives "unusable_outage_rate". The mutant that swaps the handler order must die.
  2. Two causes at once: one generator with a refused basis and another with a rate outside [0, 1). The test asserts which code wins and why, and the order is written in the code comment (GK B (94), second ruling).
  3. The catch-all `except ValueError` now labels every ValueError from `fleet_and_residual` and `build_copt_payload` as a rate problem. The builder lists every ValueError those two can raise. Each one that is not a rate gets its own code, or the plan says why the rate label is true for it. The stated cause is derived from what actually binds.
  4. New codes go in new fragments only (the metric-ledger `.d` file and any tool-error-kinds fragment the manifest can see). Base files are left alone, and the manifest and ledger tests run at the trial merge.
  5. Per GK A (62)'s second ruling, every handler of the parent error is checked for user-facing text. The basis text (asset name and basis) reaches chat only as data in the refusal detail, never as `str(exc)` interpolated into a sentence the model reads as instructions. Test that the chat-facing payload carries the code, plus the asset and basis as fields.
  6. Mutants on the `copt_calculations.py` delta, with the table in the PR body.
- Rulings after the plan (GK B (106)): the "Refusals:" text in the `validity` of the six existing copt-screening rows is edited in place (a duplicate (profile, metric) fails the ledger merge, so a new fragment cannot carry it); the refusal detail is `[{asset, basis}]`, at most 20 entries, each string cut, with a count of the rest.
