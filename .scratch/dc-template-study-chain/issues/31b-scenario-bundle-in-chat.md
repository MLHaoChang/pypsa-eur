<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 31b The scenario bundle ("Three futures") in chat

Status: needs-triage
Model: claude-opus-5-5
Review: GK B + UX
Blocked by: none
Size: M
Source: issue 31. The bundle's surfaces shipped in PR B without a chat tool (not_via_chat entry `scenario_bundle`, disposition `manual`).
Confidentiality: SAGC-1 and GC-TEXT-1.

## Problem

The scenario bundle's routes have no chat tool, so the assistant cannot make, run, follow, stop or compare the three futures:

- `GET /api/projects/{name}/scenario-bundle`
- `POST /api/projects/{name}/scenario-bundle`
- `DELETE /api/projects/{name}/scenario-bundle`
- `POST /api/projects/{name}/scenario-bundle/run`
- `POST /api/projects/{name}/scenario-bundle/abort`
- `PATCH /api/projects/{name}/scenario-bundle/forks/{slot}`

A user who asks in chat to compare three futures is pointed to the Three futures line on the Improve card (the dc-study-chain workflow's operate step) or the Scenarios tree's Three futures node.

## Fix

A read tool that reports the run's status, each future's step and the comparison in the manager's words (`pypsa-gui/frontend/src/pages/scenarioBundle/bundleWords.ts`), and create, run, stop and override tools behind the usual confirmation (three queued chain runs). Then drop the `held-by-spec` declarations in `pypsa-gui/backend/smoke/assistant_route_parity_declarations.d/claude-dc-chain-31-scenario-bundle-b-surfaces.json` and the not_via_chat entry.

## Comments
