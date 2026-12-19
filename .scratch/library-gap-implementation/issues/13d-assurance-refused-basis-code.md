<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-13d: The COPT assurance check reports a refused outage basis as "unusable_outage_rate"

Status: needs-triage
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
