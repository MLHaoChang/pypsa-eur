<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15d The party's scenario columns are not shown for a branched scenario, and not checked in the real app

Status: ready-for-agent
Parent: issue 15 (K5), box 3. Found in the 2026-12-19 audit.
Model: sonnet. Review: UX.

## Problem

`GET /api/results/party-scenarios` reads only a project's sensitivity runs (children with a `sensitivity_case.json`, written by the chat's `run_sensitivity_sweep`). A scenario the user branches from the project, solves and runs the case on has its own stored party NPVs but is not listed, and the view says nothing about it. The box asks for "the project's scenarios", "so a tenant can compare designs". With the chat off, no sensitivity run can be made, so the table has never been seen in the real app.

## Evidence

2026-12-19, rig `shots/k5-e2e/shoot.mjs`: the solved DC base (20 MW PV) was branched with `POST /projects/{base}/scenarios` (type `scenario`), the PV set to 40 MW, solved, case run. The scenario's own report: landlord €15.1 m, tenant €6.5 m. The route then returned `{"scenarios":[]}` for landlord, tenant and site; "Across scenarios" did not render.

## Acceptance criteria

- [ ] Decide which projects count as the base's scenarios for the party columns: sensitivity runs only (and say so in the view) or also branched scenarios with a stored case.
- [ ] A branched scenario with a stored report appears with its party NPV, or the view says why none is shown.
- [ ] Real-app run: a base and a second design side by side for the tenant, light and dark small shots.
