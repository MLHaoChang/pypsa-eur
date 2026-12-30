<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 39 The planned mix's availability leaves out the common-cause groups and does not say so

Status: ready-for-agent
Size: S
Review: GK A; UX for the words
Source: review of #3502, 2026-12-29; read in the code, not reproduced in the app. GK A2 (14) asked for the issue.

## What

`_availability` in `services/study_chain/mix.py` reads `period_rbds(n)` without the project's saved common-cause groups, and adds no note. Two units that share a cause count as independent, so the availability can read better than the plan is. The other studies either count the groups or add `ram_inputs.not_modelled_note`.

## Acceptance

- [ ] With a saved group, the mix's availability counts it, cut to each period's diagram as the FMECA does (`_groups_there`), or the result says that groups are not counted. GK decides which on the plan.
- [ ] A group that a period cuts is named, as in the failure table.
- [ ] A project without groups keeps its payload byte for byte.
- [ ] A test compares the figure with `common_cause.availability` on a small case.

## Files

`pypsa-gui/backend/services/study_chain/mix.py`, `pypsa-gui/backend/services/adequacy/fmea_sweep_runner.py` (`_groups_there`), `pypsa-gui/backend/services/adequacy/ram_inputs.py` (`not_modelled_note`)
