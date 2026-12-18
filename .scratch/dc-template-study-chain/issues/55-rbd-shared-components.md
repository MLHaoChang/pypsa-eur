<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 55 RBD: shared components on several paths

Status: needs-triage
Model tier: opus
Review: GK A
Blocked by: 13
Size: M
Source: GK A plan verdict on issue 13 (C5)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

`services/adequacy/rbd.py` (issue 13) refuses a component that appears more than once in the tree, because its closed form multiplies availabilities as if every failure were independent. A shared busbar, switchboard or protection relay that sits on two redundant paths is the common data-centre case. Evaluate such diagrams exactly, by pivotal decomposition on the shared component (condition on it up and down) or by minimal cut sets, and let the MC cross-check use one path per shared component.

This is distinct from issue 15 (beta-factor common-cause groups): a shared component is one physical unit, not correlated failures of separate units.

## Acceptance

- A bridge or shared-busbar case matches its pivotal-decomposition closed form (test)
- The MC with the shared component sampled once agrees with it
- Trees without repeated components give the same numbers as before

## Files

`services/adequacy/rbd.py`
