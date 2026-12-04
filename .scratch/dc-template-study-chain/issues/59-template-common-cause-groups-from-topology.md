<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 57 Template common-cause groups from topology

Status: needs-triage
Model tier: opus
Review: GK A
Blocked by: 15
Size: M
Source: GK A plan verdict on issue 15 (follow-up)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

Issue 15 added beta-factor common-cause groups (`services/adequacy/common_cause.py`), opt-in by component name, with no default β in `template_rbd`. Add a `template_groups(model, beta)` helper that proposes the three group kinds from the diagram's topology, never from names: the units of one `bop.fuel_pool` (gas supply), the chiller trains of the cooling plant (shared cooling), and the units behind one switchgear branch (shared switchgear). β stays a user input with its source named; no site default without a public source.

## Acceptance

- Membership is derived from the tree and the network's topology; a renamed block does not change it (test)
- `template_rbd` results are unchanged unless groups are applied

## Files

`pypsa-gui/backend/services/adequacy/common_cause.py`, `bop.py`
