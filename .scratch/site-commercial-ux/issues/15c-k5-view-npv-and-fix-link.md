<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15c The party view shows no NPV of its own and links to a fix for one reason only

Status: done
Parent: issue 15 (K5), boxes 1 and 2. Found in the 2026-12-19 audit.
Model: sonnet. Review: UX.

## Problem

Results > Investment case > "My view against the counterfactual" lists a party's flows, but its NPV line reads "NPV: see above." (`PartyView.tsx:104`). The figure is in "NPV by party" above it. A tenant reading their own view has the change in cash by flow but not their NPV against BAU beside it. For a party whose NPV is not established, the sentence is right ("Not established: <reason>."), but the Finance link shows only for `wacc_nominal_missing` (`PartyView.tsx:107`); for `party_lines_outside_owner_case`, `party_amount_unknown` and `counterfactual_not_established` the reader gets no link to where it is fixed.

## Evidence

2026-12-19 run, `shots/k5-e2e/k5-e2e-3-my-view-tenant-{light,dark}.small.png`: the Tenant view, NPV line "NPV: see above.", while "NPV by party" shows Tenant € 819 k (`-1`).

## Acceptance criteria

- [x] The chosen party's view shows its NPV figure (from the same `party_npv` payload, whole units, `signedMoney`), not a pointer.
- [x] Each not-established reason that the board or Finance inputs can fix links to where it is fixed: `party_lines_outside_owner_case` to section 7, `wacc_nominal_missing` to Finance inputs. The other reasons (`party_amount_unknown`, `counterfactual_not_established`, `party_has_no_lines`, `party_npv_not_established`) get no link: their causes are owner-level or have no named board field (UX (56) rule af; coordinator v94 ruling, replacing the earlier three-reason wording).
- [x] Tests pin the figure and each reason's link.
