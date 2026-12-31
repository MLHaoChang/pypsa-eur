<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 59 Template common-cause groups from topology

Status: needs-triage; partly done (#2760), checked 2026-12-30; left: The app reads shared-failure groups a project already has, but it still does not propose any from how the site is wired.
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

- FMECA (issue 16, GK A on #2367): `build_fmeca_payload` in `fmea_sweep_runner.py` passes these groups to `fmeca.fmeca_table(..., groups=...)`. Each shock then gets its own row on `GET /api/results/fmeca`, in the xlsx and in the results workbook's FMECA table. Test it over HTTP: a template with a group shows a `common-cause shock` row.

## Files

`pypsa-gui/backend/services/adequacy/common_cause.py`, `bop.py`, `fmea_sweep_runner.py` (`build_fmeca_payload`)
