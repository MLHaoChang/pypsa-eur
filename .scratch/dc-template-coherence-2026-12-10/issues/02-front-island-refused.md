<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The front fails on both DC templates (`island_refused`)

Status: ready-for-agent
Type: bug
Model: Opus. Review: GK A.
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 4.

## Problem

Results › Reliability › "Cost, reliability and CO₂ front" fails every point on both templates: "No point solved (island_refused: island constraints are on, but the project has no island_config.json to read the ride-through requirements from)" (`services/solver_service.py:1977`). The Grid study panel shows a filled island configuration and the Control tab names `island_config.json` as its model, so the user sees the input that the front says is missing. The raw code `island_refused:` reaches the UI (UX rule: no engine key prefix, #1466).

## Acceptance criteria

- [ ] A fresh project from either DC template runs the front with its defaults and returns at least two solved points.
- [ ] The front reads the island requirements from the same source as the Grid study panel and the Control tab (template `ISLAND_CONFIG`, `project_templates/eh_templates.py:2541,2629`), or the template writes the sidecar at create.
- [ ] A remaining refusal opens with the field label and names the action ("Island requirements: not saved yet. Save them in Grid study."), with no `island_refused:` prefix.
- [ ] Test: both templates' front runs at the fixture size.

## Likely files

`services/solver_service.py`, `services/adequacy/front.py`, `services/adequacy/front_runner.py`, `project_templates/eh_templates.py`, `frontend/src/pages/results/front/FrontView.tsx`.