<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 54 The CO2 cap counts fuel-curve CO2

Status: needs-triage
Review: GK A
Blocked by: 02
Size: M
Source: follow-up from issue 02 (PR #2310), GK A (43) condition 1
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

The CO2 limit goal (`services/solver/co2_cap.py`) counts a generator's CO2 as `p / efficiency`. A generator with a fuel curve (`services/fuel_curve.py`) burns no-load fuel per module on plus a slope, so the two disagree, and `fuel_curve.co2_cap_refusal` refuses the combination. With issue 02's CCGT turned on (`ccgt_candidate: true`), a DC study cannot use the CO2 goal. Make the cap's rebuilt rows count the fuel-curve CO2 (no-load × `p_nom_mod` × status + slope × p, times the carrier's intensity), and then lift the refusal.

## Acceptance

- The DC template with the CCGT on solves under a binding CO2 goal, and the cap's tonnes equal the emissions view's (test).
- A hand network checks the no-load term against a hand-summed literal.
- The `ccgt_co2_goal` ledger row and the `_add_ccgt` docstring are updated.
