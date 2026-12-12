<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 80 — Investment case line before a run, on a no-load project the registry does not call no-load

Status: needs-triage
Review: UX + GK B
Blocked by: none
Size: S
Source: te 64 (GK B on the N1 plan point, Option A accepted), follow-up.
Severity: wording
Journey fit: results for a site with no Load that was not made from a generation-only template.

## What

te 64 words the investment case of a plant with no Load from two rules:

- after a run, the engine's: the network has no Load (`_no_load_flag` in
  `backend/services/results/finance_case.py`), so the line reads "Compared with: no plant." (or "the
  existing equipment only");
- before a run, the registry's `no_load` (`flow_scope.no_load_plant`: the template is generation-only AND the
  network has no Load), so Expert reads "Not run yet. The investment case compares the site with this design
  against the same site without the owner's new equipment."

They agree on every shipped template (pinned by
`tests/test_ic_no_plant_counterfactual.py::test_every_shipped_template_flags_exactly_where_the_registry_says_no_load`).
A project with no Load whose template is not generation-only, or that has no template, keeps the load sentence
before a run ("…paying for its energy as it does today"), which is false for it, and reads "no plant" after.

## Acceptance

- On such a project, the line before a run says nothing about paying for energy, in Expert and Guided.
- The registry's `no_load` keeps its flow-scope meaning (reliability offered or not) unless GK rules otherwise.
